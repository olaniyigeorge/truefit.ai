# TrueFit.ai

Model-agnostic voice agent infrastructure, with AI interviews as the first application built on it.

TrueFit.ai runs real-time voice conversations between a person and an AI agent. The agent runtime talks to any realtime model through one small interface, so you can swap Gemini Live for OpenAI Realtime (or fail over between them) without touching the agent, the tools or the audio path.

**Stack:** FastAPI, WebRTC, Gemini Live API, OpenAI Realtime, React, PostgreSQL, Redis

## Status

This project is mid-pivot from a single AI interview product to reusable voice infrastructure. Here is where things stand, so you know what is real today.

| Area | State |
|------|-------|
| Interview product (jobs, candidates, live interviews, evaluations) | Working |
| Asynchronous interview evaluations and report artifacts | Implemented; production worker recovery and alerting are release gates |
| Gemini Live and OpenAI Realtime adapters, env-driven selection, open-time fallback | Working |
| `soro`, the extracted SDK (port, runtime, adapters) | Working, the interview app imports it |
| Second use case: meeting copilot that guides you from your personal knowledge base | Planned |
| Composed pipeline for free and open models (streaming STT, open LLM, TTS) | Built; local models are opt-in |
| Eval pipeline (per-provider comparison, latency, tool-call correctness) | Built; scripted scenarios pass |
| SDK and hosted API | Planned |

The full assessment, gaps and plan live in [docs/voice-infra-pivot.md](./docs/voice-infra-pivot.md).

## How it fits together

The code follows a hexagonal layout. The core never imports infrastructure, and a test enforces that.

```
Browser mic/speaker
      |  WebRTC (Opus 48kHz)
      v
AudioBridge (resamples to the adapter's declared rates, 16kHz in and 24kHz out today)
      |
      v
VoiceAgentRuntime  <---- system prompt, tools, opening message, callbacks
      |  LiveSessionPort (normalised events)
      v
GeminiLiveAdapter | OpenAIRealtimeAdapter | FallbackLiveAdapter
```

- **`LiveSessionPort`** (`packages/soro/src/soro/ports.py`) is the seam between agents and providers. Providers emit normalised `(event_type, data)` events: `audio`, `text`, `input_text`, `tool_call`, `turn_complete`, `interrupted`, `session_ending`. Each adapter also declares `capabilities` (sample rates, image support, whether it has native turn detection) and takes provider-neutral `ToolSpec` tools.
- **`VoiceAgentRuntime`** (`soro.runtime`) owns the send loop, the receive loop, tool dispatch and lifecycle. It depends only on the port.
- **`ToolRegistry`** keeps each tool's declaration and handler together, so a mismatch fails at startup instead of mid-call.
- **`create_live_adapter`** (`soro.adapters.factory`) picks the provider from arguments you pass in and wraps it in a fallback if one is set. The app's `truefit_infra/llm/factory.py` just feeds it the app config.

A new use case supplies four things and reuses everything else:

```python
runtime = VoiceAgentRuntime(
    adapter=create_live_adapter(),
    system_prompt="You are a note taker...",
    tools=ToolRegistry().register(NOTE_DECLARATION, save_note),
    audio_input_stream=mic_chunks,          # 16kHz mono s16 PCM
    callbacks=RuntimeCallbacks(on_audio_output=play),
    opening_message="Say hello and ask what we are working on.",
)
await runtime.run()
```

`LiveInterviewAgent` is the reference consumer: it supplies the interview prompt, tools and handlers and delegates the rest to the runtime.

## Choosing a model provider

Set these in `examples/truefit/backend/.env`:

```
LLM_PRIMARY_PROVIDER=gemini      # gemini | openai | composed (free, local)
LLM_FALLBACK_PROVIDER=none       # gemini | openai | composed | none
GEMINI_API_KEY=...
GEMINI_LIVE_MODEL=...            # optional, overrides the Gemini Live model
OPENAI_API_KEY=...               # only needed if OpenAI is primary or fallback
OPENAI_REALTIME_MODEL=...        # optional, defaults to gpt-realtime-mini-2025-12-15
VOICE_TURN_DETECTOR=silero       # silero | energy, decides when the candidate stops talking
COMPOSED_LLM_BASE_URL=...        # composed only: a local OpenAI-compatible server (llama.cpp, Ollama)
COMPOSED_LLM_MODEL=...           # composed only: a tool-calling model, 7B class for interviews
COMPOSED_TTS_VOICE=...           # composed only: path to a Piper voice .onnx
```

Fallback happens when the primary fails to open a session (network, auth, timeout) or fails before it has produced any output, in which case the opening message is replayed on the fallback. A session that dies after the conversation has started is not recovered by the wrapper, but the Gemini adapter reconnects and resumes its own session on transient errors.

## Local setup across platforms

The setup detects the operating system and CPU architecture and keeps platform-specific
service handling in the setup layer. Install Python 3.12, Node.js, pnpm, PostgreSQL,
Redis, Ollama and Git for your platform first.

```bash
# macOS or Linux (Bash)
SKIP_MODELS=1 bash scripts/setup-local-composed.sh
```

On Windows, run PowerShell as a normal user from the repository root:

```powershell
.\scripts\setup-local-composed.ps1 -SkipModels
```

Omit `SKIP_MODELS=1` or `-SkipModels` when the local Whisper, Piper and Ollama
models should be downloaded. The model files are architecture-dependent native
runtime workloads; the setup reports the detected architecture and lets the
package installers select compatible wheels. If a service is managed externally
(Docker, WSL, Postgres.app, Homebrew, systemd), start it before setup.

Put a local recording such as `caller.m4a` in
`packages/soro/examples/audio/`. Complete the setup with models enabled, then
run:

```bash
bash scripts/setup-local-composed.sh
make soro-audio
afplay packages/soro/examples/audio/soro-reply.wav
```

The setup installs the Python dependencies and local Whisper/Piper/Ollama models.
`make soro-audio` converts the input to 16 kHz mono WAV, streams it through the
composed Soro adapter, and saves the spoken response in
`packages/soro/examples/audio/soro-reply.wav`. Choose another recording with
`make soro-audio SORO_AUDIO_INPUT=path/to/recording.m4a`; if you used a
different Ollama model during setup, pass it with `SORO_AUDIO_MODEL=model-name`.

## Project structure

```
truefit.ai/
  packages/
    soro/                     The SDK: port, runtime, adapters, tools. Depends on no app.
      src/soro/  ports, tools, runtime/, adapters/, audio/ (turn detection),
                 transport/ (WebRTC bridge), testing
      tests/  examples/  scripts/   Tests, runnable examples, release smoke test
  examples/truefit/           The interview app, a reference consumer of Soro
    frontend/                 Vite, React, TypeScript
      src/  components, pages, hooks, helpers, context, providers, lib
    backend/
      src/
        truefit_api/          HTTP and WebSocket transport
          api/v1/http/        auth, users, orgs, jobs, candidates,
                              applications, interviews, turn, health
          api/v1/ws/          interview_websocket.py
        truefit_core/         Domain and application logic (no infra imports)
          domain/             job, candidate, interview, evaluation, ...
          application/        ports, commands, query, services
          agents/
            interviewer/      Interview prompt, tools, handlers, agent
            evaluator/
        truefit_infra/        Adapters
          llm/                factory (feeds app config to Soro), gemini_llm
          realtime/           WebRTC client and signaling (the audio bridge lives in Soro)
          db/  auth/  cache/  queue/  config.py
        truefit_workers/      Evaluation and report workers
      tests/                  unit, integration, e2e
      alembic/                Database migrations
  docs/                       Architecture, API and auth, pivot review
  scripts/                    dev.sh, deploy.sh, setup-gcp.sh
  Makefile  CONTRIBUTING.md  SECURITY.md  LICENSE
```

## Quick start

**Prerequisites:** Python 3.12, Node.js 18+, pnpm, PostgreSQL, Redis

```bash
git clone https://github.com/olaniyigeorge/truefit.ai.git
cd truefit.ai

make setup        # creates the backend venv, installs deps, copies env files
# set examples/truefit/backend/.env and examples/truefit/frontend/.env

cd examples/truefit/backend && .venv/bin/alembic upgrade head && cd ../../..
make dev          # starts backend (port 8000) and frontend together
```

Or run each side on its own with `make dev-backend` and `make dev-frontend`. Interactive API docs are at `http://localhost:8000/api/docs` while the backend runs.

## Testing

```bash
make soro-test                  # the SDK
cd examples/truefit/backend && .venv/bin/python -m pytest tests   # the app: unit and integration
```

The suites use fake providers and in-memory SQLite, so they need no API keys, database or Redis. They cover the runtime, the fallback adapter, the factory, the interview agent and tools, the domain, and the layer boundary between core and infrastructure.

## Documentation

| Doc | Description |
|-----|-------------|
| [docs/voice-infra-pivot.md](./docs/voice-infra-pivot.md) | Pivot assessment, gaps, progress and plan |
| [docs/production-readiness-plan.md](./docs/production-readiness-plan.md) | Combined TrueFit + Soro release plan and remaining production gates |
| [docs/build-plan.md](./docs/build-plan.md) | How the next four roadmap items get built, file by file |
| [docs/architecture.md](./docs/architecture.md) | System design, components, real-time audio path, data model |
| [docs/api.md](./docs/api.md) | Authentication, REST endpoints, WebSocket events, configuration |
| [docs/about.md](./docs/about.md) | Project story |
| [packages/soro/README.md](./packages/soro/README.md) | The Soro SDK |
| [CONTRIBUTING.md](./CONTRIBUTING.md) | Local setup, conventions, how to contribute |
| [SECURITY.md](./SECURITY.md) | Vulnerability reporting, secrets management |

## Contributing

Contributions are welcome. See [CONTRIBUTING.md](./CONTRIBUTING.md) to get started.

## License

[MIT](./LICENSE)
