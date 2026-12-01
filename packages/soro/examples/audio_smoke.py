"""Send one WAV utterance through a live Soro adapter and save its audio reply.

Prepare a mono, 16 kHz, signed 16-bit PCM WAV, then run for example:

    GEMINI_API_KEY=... python examples/audio_smoke.py caller.wav --provider gemini

The model's spoken response is written to ``examples/audio/soro-reply.wav``. This exercises
real audio input and output without requiring a live microphone or speakers.
"""

from __future__ import annotations

import argparse
import asyncio
import wave
from pathlib import Path

from soro import RuntimeCallbacks, ToolRegistry, VoiceAgentRuntime, create_live_adapter
from soro.evals.audio_fixtures import FRAME_MS, RATE, load_wav_frames
from soro.ports import LiveSessionPort


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="mono 16 kHz s16 PCM WAV with a spoken utterance")
    parser.add_argument(
        "--output", type=Path, default=Path(__file__).parent / "audio" / "soro-reply.wav"
    )
    parser.add_argument("--provider", choices=("gemini", "openai", "composed"), default="gemini")
    parser.add_argument(
        "--silence-seconds",
        type=float,
        default=1.0,
        help="silence appended after the caller audio to let provider VAD close the turn",
    )
    parser.add_argument(
        "--timeout", type=float, default=120.0, help="seconds to wait for the spoken response"
    )
    return parser.parse_args()


async def run_audio_smoke(
    input_path: Path,
    output_path: Path,
    *,
    adapter: LiveSessionPort,
    silence_seconds: float = 1.0,
    timeout: float = 120.0,
) -> None:
    if silence_seconds < 0:
        raise SystemExit("--silence-seconds must be zero or greater")

    frames = load_wav_frames(input_path)
    if not frames:
        raise SystemExit(f"{input_path} contains no complete 20 ms audio frames")

    silence_frames = round(silence_seconds * 1000 / FRAME_MS)
    silence = b"\x00" * len(frames[0])
    finished = asyncio.Event()
    output_chunks: list[bytes] = []
    runtime: VoiceAgentRuntime | None = None

    async def caller_audio():
        for frame in frames:
            yield frame
            await asyncio.sleep(FRAME_MS / 1000)
        for _ in range(silence_frames):
            yield silence
            await asyncio.sleep(FRAME_MS / 1000)
        await asyncio.wait_for(finished.wait(), timeout=timeout)

    async def on_audio(pcm: bytes) -> None:
        output_chunks.append(pcm)

    async def on_text(text: str) -> None:
        print(f"Agent: {text}")

    async def on_input_text(text: str) -> None:
        print(f"Caller transcript: {text}")

    async def on_turn_complete() -> None:
        finished.set()
        if runtime is not None:
            runtime.stop("audio smoke turn complete")

    runtime = VoiceAgentRuntime(
        adapter=adapter,
        system_prompt=(
            "You are in a voice audio check. Briefly acknowledge what the caller said. "
            "Do not call tools."
        ),
        tools=ToolRegistry(),
        audio_input_stream=caller_audio(),
        callbacks=RuntimeCallbacks(
            on_audio_output=on_audio,
            on_text_output=on_text,
            on_input_text_output=on_input_text,
            on_turn_complete=on_turn_complete,
        ),
    )
    await asyncio.wait_for(runtime.run(), timeout=timeout + 30)

    if not output_chunks:
        raise RuntimeError("The provider completed the turn but returned no audio")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(output_path), "wb") as reply:
        reply.setnchannels(1)
        reply.setsampwidth(2)
        reply.setframerate(adapter.capabilities.output_sample_rate)
        reply.writeframes(b"".join(output_chunks))
    print(f"Saved {len(output_chunks)} audio chunks to {output_path}")
    print(
        f"Input: {RATE} Hz mono s16 PCM; output: {adapter.capabilities.output_sample_rate} Hz mono s16 PCM"
    )


async def run() -> None:
    args = parse_args()
    adapter = create_live_adapter(args.provider, "none")
    await run_audio_smoke(
        args.input,
        args.output,
        adapter=adapter,
        silence_seconds=args.silence_seconds,
        timeout=args.timeout,
    )


if __name__ == "__main__":
    asyncio.run(run())
