from __future__ import annotations

import wave
from pathlib import Path

import pytest

from examples.audio_smoke import run_audio_smoke
from soro.testing import FakeLiveAdapter


@pytest.mark.asyncio
async def test_audio_smoke_streams_input_and_saves_provider_audio(tmp_path: Path) -> None:
    caller_path = tmp_path / "caller.wav"
    with wave.open(str(caller_path), "wb") as caller:
        caller.setnchannels(1)
        caller.setsampwidth(2)
        caller.setframerate(16_000)
        caller.writeframes(b"\x01\x00" * 320 * 3)

    reply_pcm = b"\x02\x00" * 240
    adapter = FakeLiveAdapter(
        events=[("audio", reply_pcm), ("turn_complete", None)],
        hold_open_until_audio=1,
    )
    reply_path = tmp_path / "nested" / "reply.wav"

    await run_audio_smoke(
        caller_path,
        reply_path,
        adapter=adapter,
        silence_seconds=0,
        timeout=1,
    )

    assert adapter.audio
    with wave.open(str(reply_path), "rb") as reply:
        assert reply.getnchannels() == 1
        assert reply.getsampwidth() == 2
        assert reply.getframerate() == 24_000
        assert reply.readframes(reply.getnframes()) == reply_pcm
