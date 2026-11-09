#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_HOST="${APP_HOST:-127.0.0.1}"
APP_PORT="${APP_PORT:-8000}"
COMMAND=(python3 -m uvicorn app.main:app --host "$APP_HOST" --port "$APP_PORT")

if [[ "${1:-}" == "--dry-run" ]]; then
  printf 'cd %q &&' "$ROOT_DIR/backend"
  printf ' %q' "${COMMAND[@]}"
  printf '\n'
  exit 0
fi

cd "$ROOT_DIR/backend"
exec "${COMMAND[@]}"
