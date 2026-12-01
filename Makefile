.PHONY: dev dev-backend dev-frontend setup lint format test soro-test soro-smoke soro-testpypi soro-audio

RUFF ?= ruff
PYTHON = python3.12
SORO_AUDIO_INPUT ?= packages/soro/examples/audio/caller.m4a
SORO_AUDIO_WAV ?= /tmp/soro-caller-16k.wav
SORO_AUDIO_REPLY ?= packages/soro/examples/audio/soro-reply.wav
SORO_AUDIO_MODEL ?= qwen2.5:7b
SORO_AUDIO_VOICE ?= examples/truefit/backend/models/piper/en_US-lessac-medium.onnx

## Run backend + frontend together in dev mode
dev:
	@PYTHON="$(PYTHON)" bash scripts/dev.sh

## Run only the backend (bootstraps venv if missing)
dev-backend:
	@[ -d examples/truefit/backend/.venv ] || ($(PYTHON) -m venv examples/truefit/backend/.venv && cd examples/truefit/backend && .venv/bin/pip install -r requirements.txt)
	@examples/truefit/backend/.venv/bin/python -c 'import sys; assert sys.version_info[:2] == (3,12), "Backend venv must use Python 3.12; recreate examples/truefit/backend/.venv with make setup."'
	@[ -f examples/truefit/backend/.env ] || cp examples/truefit/backend/.env.example examples/truefit/backend/.env
	@cd examples/truefit/backend && .venv/bin/python run.py

## Run only the frontend (bootstraps deps if missing)
dev-frontend:
	@[ -d examples/truefit/frontend/node_modules ] || (cd examples/truefit/frontend && pnpm install)
	@[ -f examples/truefit/frontend/.env ] || cp examples/truefit/frontend/.env.example examples/truefit/frontend/.env
	@cd examples/truefit/frontend && pnpm dev

## Bootstrap both apps without starting them
setup:
	@[ -x examples/truefit/backend/.venv/bin/python ] || $(PYTHON) -m venv examples/truefit/backend/.venv
	@examples/truefit/backend/.venv/bin/python -c 'import sys; assert sys.version_info[:2] == (3,12), "Backend venv must use Python 3.12; recreate examples/truefit/backend/.venv."'
	@examples/truefit/backend/.venv/bin/python -m pip install --upgrade pip -q
	@cd examples/truefit/backend && .venv/bin/python -m pip install -r requirements.txt
	@[ -f examples/truefit/backend/.env ] || cp examples/truefit/backend/.env.example examples/truefit/backend/.env
	@cd examples/truefit/frontend && pnpm install
	@[ -f examples/truefit/frontend/.env ] || cp examples/truefit/frontend/.env.example examples/truefit/frontend/.env

## Lint Python (ruff) and the frontend (eslint)
lint:
	@$(RUFF) check packages/soro examples/truefit/backend
	@$(RUFF) format --check packages/soro examples/truefit/backend
	@cd examples/truefit/frontend && pnpm lint

## Format Python with ruff
format:
	@$(RUFF) format packages/soro examples/truefit/backend
	@$(RUFF) check --fix packages/soro examples/truefit/backend

## Tests for Soro and the TrueFit backend (SQLite, no Postgres)
test: soro-test
	@cd examples/truefit/backend && .venv/bin/python -m pytest tests -q

## Run the Soro SDK unit tests
soro-test:
	@examples/truefit/backend/.venv/bin/python -c 'import sys; assert sys.version_info[:2] == (3,12), "Backend venv must use Python 3.12; run make setup."'
	@cd packages/soro && ../../examples/truefit/backend/.venv/bin/python -m pytest tests -q

## Build Soro, install the wheel into a clean venv and smoke test it (no upload, no keys)
soro-smoke:
	@cd packages/soro && PYTHON="$(PYTHON)" EXTRAS=$${EXTRAS:-gemini,openai,webrtc,vad,openapi,mcp} scripts/test_from_testpypi.sh local

## Convert a caller recording and run it through the local composed Soro adapter
soro-audio:
	@test -f "$(SORO_AUDIO_INPUT)" || (echo "Audio file not found: $(SORO_AUDIO_INPUT)"; exit 1)
	@test -s "$(SORO_AUDIO_VOICE)" || (echo "Piper voice not found: $(SORO_AUDIO_VOICE). Run bash scripts/setup-local-composed.sh first."; exit 1)
	@command -v ffmpeg >/dev/null 2>&1 || (echo "ffmpeg is required to convert $(SORO_AUDIO_INPUT) to WAV."; exit 1)
	@curl -sf http://127.0.0.1:11434/v1/models >/dev/null || (echo "Ollama is not responding at http://127.0.0.1:11434; run ollama serve."; exit 1)
	@ffmpeg -hide_banner -loglevel error -y -i "$(SORO_AUDIO_INPUT)" -ar 16000 -ac 1 -c:a pcm_s16le "$(SORO_AUDIO_WAV)"
	@SORO_LLM_BASE_URL=http://127.0.0.1:11434/v1 SORO_LLM_MODEL="$(SORO_AUDIO_MODEL)" SORO_STT_MODEL=base.en SORO_PIPER_VOICE="$(abspath $(SORO_AUDIO_VOICE))" PYTHONPATH="$(CURDIR)/packages/soro/src" examples/truefit/backend/.venv/bin/python packages/soro/examples/audio_smoke.py "$(SORO_AUDIO_WAV)" --provider composed --output "$(SORO_AUDIO_REPLY)"

## Install a version already uploaded to TestPyPI and smoke test it: make soro-testpypi VERSION=0.1.0
soro-testpypi:
	@[ -n "$(VERSION)" ] || (echo "usage: make soro-testpypi VERSION=0.1.0"; exit 1)
	@cd packages/soro && PYTHON="$(PYTHON)" EXTRAS=$${EXTRAS:-gemini,openai,webrtc,vad,openapi,mcp} scripts/test_from_testpypi.sh testpypi $(VERSION)
