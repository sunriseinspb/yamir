#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
if [[ -z "${PYTHON_BIN:-}" ]]; then if [[ -x "$ROOT_DIR/.venv/bin/python" ]]; then PYTHON_BIN="$ROOT_DIR/.venv/bin/python"; else PYTHON_BIN="python3"; fi; fi
PORT="${NEUROLAB_PORT:-8797}"; EXTRA_ARGS=()
[[ "${NEUROLAB_NO_OPEN:-0}" != "1" ]] && EXTRA_ARGS+=(--open)
cd "$ROOT_DIR"
if command -v caffeinate >/dev/null 2>&1; then exec caffeinate -i "$PYTHON_BIN" -m neurolab.server --host 127.0.0.1 --port "$PORT" "${EXTRA_ARGS[@]}" "$@"; fi
exec "$PYTHON_BIN" -m neurolab.server --host 127.0.0.1 --port "$PORT" "${EXTRA_ARGS[@]}" "$@"
