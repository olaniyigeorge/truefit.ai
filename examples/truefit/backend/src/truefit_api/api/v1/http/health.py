from __future__ import annotations

import asyncio
import time
import os
from typing import Any, Dict

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse
from sqlalchemy import text

from src.truefit_infra.db.database import db_manager
from src.truefit_infra.cache.redis_cache import redis_client
from src.truefit_infra.config import AppConfig
from src.truefit_infra.queue.redis_queue import RedisQueueAdapter

health_router = APIRouter(tags=["health"])


async def _check_database() -> Dict[str, Any]:
    try:
        async with db_manager.get_session() as session:
            await session.execute(text("SELECT 1"))
        return {"status": "ok"}
    except Exception as e:
        return {"status": "down", "error": str(e)}


async def _check_cache() -> Dict[str, Any]:
    try:
        status = await redis_client.is_healthy()
        return {"status": "ok"} if status else {"status": "down", "error": "Cache is not healthy"}
    except Exception:
        return {"status": "down", "error": "Cache is not healthy"}


async def _check_llm() -> Dict[str, Any]:
    key = AppConfig.GEMINI_API_KEY.lower()
    if AppConfig.GEMINI_API_KEY and "your_" not in key and "change_me" not in key:
        return {"status": "ok", "provider": "gemini"}
    return {"status": "down", "error": "GEMINI_API_KEY is not configured"}


async def _check_queues() -> Dict[str, Any]:
    try:
        healthy = await RedisQueueAdapter().is_healthy()
        return {"status": "ok"} if healthy else {"status": "down", "error": "Redis is unhealthy"}
    except Exception:
        return {"status": "down", "error": "Queue is not configured"}


async def _check_storage() -> Dict[str, Any]:
    try:
        if AppConfig.STORAGE_PROVIDER.lower() == "local":
            directory = os.path.abspath(os.path.expanduser(AppConfig.LOCAL_STORAGE_DIR))
            os.makedirs(directory, exist_ok=True)
            return (
                {"status": "ok"}
                if os.access(directory, os.W_OK)
                else {"status": "down", "error": "Local storage is not writable"}
            )
        if AppConfig.STORAGE_PROVIDER.lower() == "gcs" and AppConfig.GCS_BUCKET:
            from google.cloud import storage

            bucket = storage.Client().bucket(AppConfig.GCS_BUCKET)
            exists = await asyncio.to_thread(bucket.exists)
            return (
                {"status": "ok"}
                if exists
                else {"status": "down", "error": "Configured GCS bucket is unavailable"}
            )
        return {"status": "down", "error": "Storage provider configuration is incomplete"}
    except Exception:
        return {"status": "down", "error": "Storage is unavailable"}


@health_router.get("/health", include_in_schema=False)
async def health_check() -> JSONResponse:
    """
    Health endpoint. Checks all internal dependencies directly - no HTTP round-trips.
    Returns: ok | degraded | down
    """
    started = time.perf_counter()

    checks: Dict[str, Any] = {}

    checks["database"] = await _check_database()
    checks["cache"] = await _check_cache()
    checks["llm"] = await _check_llm()
    checks["queues"] = await _check_queues()
    checks["storage"] = await _check_storage()

    down = [k for k, v in checks.items() if v["status"] == "down"]
    skipped = [k for k, v in checks.items() if v["status"] == "skipped"]

    if len(down) == len(checks):
        overall = "down"
    elif down:
        overall = "degraded"
    else:
        overall = "ok"

    latency_ms = int((time.perf_counter() - started) * 1000)

    payload = {
        "status": overall,
        "service": "truefit-backend-api",
        "latency_ms": latency_ms,
        "checks": checks,
        **({"skipped": skipped} if skipped else {}),
    }

    http_status = status.HTTP_503_SERVICE_UNAVAILABLE if down else status.HTTP_200_OK
    return JSONResponse(status_code=http_status, content=payload)


@health_router.get("/", include_in_schema=False)
async def root() -> Dict[str, str]:
    return {"status": "ok"}
