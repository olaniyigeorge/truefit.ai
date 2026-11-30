"""Durable evaluator worker for completed interviews.

The database is the source of truth: completed sessions without an evaluation
remain eligible after a process restart or a transient provider failure.
Run one instance per database; a PostgreSQL advisory lock prevents overlap.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.orm import selectinload

from src.truefit_core.application.evaluation_schema import LLMEvaluationResult
from src.truefit_core.application.ports import EvaluationRequest
from src.truefit_infra.config import AppConfig
from src.truefit_infra.db.database import db_manager
from src.truefit_infra.db.models import (
    Application,
    Evaluation,
    InterviewSession,
    InterviewTurn,
    JobListing,
    MediaAsset,
)
from src.truefit_infra.llm.gemini_llm import GeminiLLMAdapter

logger = logging.getLogger("truefit.evaluation_worker")
_ADVISORY_LOCK_KEY = 741_903_221


def _transcript(turns: list[InterviewTurn]) -> list[dict[str, str]]:
    return [
        {"speaker": str(turn.speaker), "text": turn.turn_text or ""}
        for turn in sorted(turns, key=lambda item: item.seq)
        if turn.turn_text and turn.turn_text.strip()
    ]


async def _store_report(*, key: str, content: bytes) -> tuple[str, str]:
    provider = AppConfig.STORAGE_PROVIDER.lower()
    if provider == "gcs":
        if not AppConfig.GCS_BUCKET:
            raise RuntimeError("GCS_BUCKET is required when STORAGE_PROVIDER=gcs")
        from google.cloud import storage

        blob = storage.Client().bucket(AppConfig.GCS_BUCKET).blob(key)
        await asyncio.to_thread(blob.upload_from_string, content, content_type="application/json")
        return "gcs", f"gs://{AppConfig.GCS_BUCKET}/{key}"

    if provider != "local":
        raise RuntimeError(f"Unsupported STORAGE_PROVIDER: {AppConfig.STORAGE_PROVIDER}")
    root = Path(AppConfig.LOCAL_STORAGE_DIR).expanduser().resolve()
    target = (root / key).resolve()
    if root not in target.parents:
        raise ValueError("Report key escapes local storage directory")
    target.parent.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread(target.write_bytes, content)
    return "local", str(target)


async def _pending_interview_ids(limit: int = 10) -> list[uuid.UUID]:
    async with db_manager.get_session() as session:
        result = await session.execute(
            select(InterviewSession.id)
            .outerjoin(Evaluation, Evaluation.session_id == InterviewSession.id)
            .where(InterviewSession.status == "completed", Evaluation.id.is_(None))
            .order_by(InterviewSession.ended_at.asc().nullsfirst())
            .limit(limit)
        )
        return list(result.scalars().all())


async def evaluate_one(interview_id: uuid.UUID, llm: GeminiLLMAdapter) -> bool:
    """Evaluate one completed session and atomically persist result + report ref."""
    async with db_manager.get_session() as session:
        result = await session.execute(
            select(InterviewSession)
            .where(InterviewSession.id == interview_id)
            .options(
                selectinload(InterviewSession.turns),
                selectinload(InterviewSession.application).selectinload(Application.job),
            )
        )
        interview = result.scalar_one_or_none()
        if interview is None or interview.status != "completed":
            return False
        # Recheck under a row lock. The unique session_id on evaluations is the
        # final guard if an operator accidentally starts a second worker.
        await session.execute(
            select(InterviewSession.id).where(InterviewSession.id == interview_id).with_for_update()
        )
        existing = await session.execute(
            select(Evaluation.id).where(Evaluation.session_id == interview_id)
        )
        if existing.scalar_one_or_none() is not None:
            return False

        application = interview.application
        job: JobListing = application.job
        skills = [item.get("name", "") for item in (job.skills or []) if item.get("name")]
        request = EvaluationRequest(
            job_title=job.title,
            job_description=job.description,
            required_skills=skills,
            experience_level=job.experience_level,
            transcript=_transcript(interview.turns),
            custom_instructions=(job.interview_config or {}).get("custom_instructions"),
        )

    # Keep the network call outside the database transaction.
    llm_result: LLMEvaluationResult = await llm.evaluate_interview(request)
    result_data = llm_result.model_dump(mode="json")
    report_key = f"reports/{application.job.org_id}/{job.id}/{interview_id}.json"
    provider, uri = await _store_report(
        key=report_key,
        content=json.dumps(
            {
                "interview_id": str(interview_id),
                "job_id": str(job.id),
                "candidate_id": str(application.candidate_id),
                "evaluation": result_data,
            },
            indent=2,
        ).encode(),
    )

    async with db_manager.get_session() as session:
        result = await session.execute(
            select(InterviewSession).where(InterviewSession.id == interview_id).with_for_update()
        )
        interview = result.scalar_one_or_none()
        if interview is None or interview.status != "completed":
            return False
        exists = await session.execute(
            select(Evaluation.id).where(Evaluation.session_id == interview_id)
        )
        if exists.scalar_one_or_none() is not None:
            return False

        asset = MediaAsset(
            owner_type="session",
            owner_id=interview_id,
            session_id=interview_id,
            kind="report",
            storage_provider=provider,
            uri=uri,
            content_type="application/json",
            size_bytes=len(json.dumps(result_data).encode()),
        )
        session.add(asset)
        await session.flush()
        evaluation = Evaluation(
            session_id=interview_id,
            overall_score=llm_result.overall_score,
            recommendation=llm_result.recommendation.value,
            summary=llm_result.summary,
            strengths=llm_result.strengths,
            concerns=llm_result.weaknesses,
            evidence={
                "technical_score": llm_result.technical_score,
                "communication_score": llm_result.communication_score,
                "problem_solving_score": llm_result.problem_solving_score,
                "culture_fit_score": llm_result.culture_fit_score,
                "skill_scores": [score.model_dump() for score in llm_result.skill_scores],
                "model_version": llm_result.model_version,
                "is_fallback": llm_result.is_fallback,
            },
            report_asset_id=asset.id,
        )
        session.add(evaluation)
        interview.status = "evaluated"

    logger.info("Evaluated interview %s (fallback=%s)", interview_id, llm_result.is_fallback)
    return True


async def run_worker() -> None:
    db_manager.initialize(AppConfig.DATABASE_URL)
    await db_manager.create_tables()
    llm = GeminiLLMAdapter()
    poll_seconds = max(2, int(os.getenv("EVALUATION_POLL_SECONDS", "10")))
    lock_connection = await db_manager.engine.connect()
    try:
        acquired = await lock_connection.scalar(
            text("SELECT pg_try_advisory_lock(:lock_key)"), {"lock_key": _ADVISORY_LOCK_KEY}
        )
        if not acquired:
            raise RuntimeError("Another evaluation worker already holds the database lock")
        logger.info("Evaluation worker started")
        while True:
            pending_ids = await _pending_interview_ids()
            for interview_id in pending_ids:
                try:
                    await evaluate_one(interview_id, llm)
                except Exception:
                    logger.exception("Evaluation failed for interview %s; will retry", interview_id)
            await asyncio.sleep(poll_seconds)
    finally:
        await lock_connection.execute(
            text("SELECT pg_advisory_unlock(:lock_key)"), {"lock_key": _ADVISORY_LOCK_KEY}
        )
        await lock_connection.close()
        await db_manager.close()


if __name__ == "__main__":
    logging.basicConfig(level=AppConfig.LOG_LEVEL)
    asyncio.run(run_worker())
