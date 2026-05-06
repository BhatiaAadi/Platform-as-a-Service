#!/usr/bin/env bash
# Platform bootstrap: infra (Mongo + Kafka) + long-running supervisor (HTTP + lifecycle stubs).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

export PORT="${PORT:-8080}"
export PYTHONPATH="${ROOT}:${ROOT}/App${PYTHONPATH:+:${PYTHONPATH}}"

if command -v pip >/dev/null 2>&1; then
  echo "[build] pip install -e . (platform-sdk)…"
  pip install -q -e "$ROOT" || true
fi

echo "[build] Starting MongoDB and Kafka (docker compose)…"
docker compose up -d mongo kafka

echo "[build] Starting platform supervisor (uvicorn + lifecycle daemons; Ctrl+C to stop)…"
exec python -m Platform.daemons.master_supervisor
