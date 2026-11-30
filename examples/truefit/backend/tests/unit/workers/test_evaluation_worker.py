from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.truefit_workers.evaluation_worker import _store_report, _transcript
from src.truefit_infra.config import AppConfig


def test_transcript_is_ordered_and_omits_empty_turns() -> None:
    turns = [
        SimpleNamespace(seq=2, speaker="candidate", turn_text="An answer"),
        SimpleNamespace(seq=1, speaker="agent", turn_text="A question"),
        SimpleNamespace(seq=3, speaker="candidate", turn_text="  "),
    ]

    assert _transcript(turns) == [
        {"speaker": "agent", "text": "A question"},
        {"speaker": "candidate", "text": "An answer"},
    ]


@pytest.mark.asyncio
async def test_local_report_storage_writes_artifact_and_returns_uri(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(AppConfig, "STORAGE_PROVIDER", "local")
    monkeypatch.setattr(AppConfig, "LOCAL_STORAGE_DIR", str(tmp_path))
    body = b'{"recommendation":"hire"}'

    provider, uri = await _store_report(key="reports/org/job/eval.json", content=body)

    assert provider == "local"
    assert uri == str(tmp_path / "reports/org/job/eval.json")
    assert (tmp_path / "reports/org/job/eval.json").read_bytes() == body


@pytest.mark.asyncio
async def test_local_report_storage_rejects_path_escape(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(AppConfig, "STORAGE_PROVIDER", "local")
    monkeypatch.setattr(AppConfig, "LOCAL_STORAGE_DIR", str(tmp_path))

    with pytest.raises(ValueError, match="escapes"):
        await _store_report(key="../../outside.json", content=b"{}")
