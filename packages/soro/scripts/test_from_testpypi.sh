#!/usr/bin/env bash
# Build soro, upload to TestPyPI (optional), then install it into a clean venv
# and run the smoke test against the installed package.
#
#   scripts/test_from_testpypi.sh local              # build + test the wheel, no upload
#   scripts/test_from_testpypi.sh testpypi 0.1.0     # install that version from TestPyPI
#   EXTRAS=gemini,openai,webrtc,vad,openapi,mcp scripts/test_from_testpypi.sh testpypi 0.1.0
#
# Upload itself (needs a TestPyPI token):  twine upload -r testpypi dist/*
set -euo pipefail

cd "$(dirname "$0")/.."
MODE="${1:-local}"
VERSION="${2:-}"
EXTRAS="${EXTRAS:-}"
if [ -n "${PYTHON:-}" ]; then
  PYTHON_BIN="$PYTHON"
elif command -v python3.12 >/dev/null 2>&1; then
  PYTHON_BIN=python3.12
else
  PYTHON_BIN=python3
fi
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "Python interpreter '$PYTHON_BIN' was not found. Set PYTHON to an installed interpreter, e.g. PYTHON=python3.12." >&2
  exit 2
fi
echo "Using $PYTHON_BIN ($($PYTHON_BIN --version 2>&1))"
VENV="$(mktemp -d)/venv"
SPEC="soro${EXTRAS:+[$EXTRAS]}"

"$PYTHON_BIN" -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip

if [ "$MODE" = "local" ]; then
  rm -rf dist
  "$VENV/bin/pip" install -q build twine
  "$VENV/bin/python" -m build -q
  "$VENV/bin/twine" check dist/*
  "$VENV/bin/pip" install -q "$SPEC @ file://$(ls -1 "$PWD"/dist/*.whl | head -1)"
else
  [ -n "$VERSION" ] || { echo "usage: $0 testpypi <version>"; exit 1; }
  # Dependencies (websockets, av, ...) are not on TestPyPI, so pull them from PyPI.
  "$VENV/bin/pip" install -q \
    --index-url https://test.pypi.org/simple/ \
    --extra-index-url https://pypi.org/simple/ \
    "$SPEC==$VERSION"
fi

# Run from a directory that does not contain the source tree.
cd "$(mktemp -d)"
"$VENV/bin/python" "$OLDPWD/scripts/smoke_test.py" ${EXTRAS:+--extras "$EXTRAS"}
"$VENV/bin/python" "$OLDPWD/examples/offline_note_taker.py"
"$VENV/bin/python" "$OLDPWD/examples/turn_detection.py"
# connected_agent.py uses the OpenAPI connector, which needs the openapi extra.
if [[ ",$EXTRAS," == *",openapi,"* ]]; then
  "$VENV/bin/python" "$OLDPWD/examples/connected_agent.py"
fi
echo "venv kept at $VENV"
