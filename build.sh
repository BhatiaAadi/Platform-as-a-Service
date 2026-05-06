#!/usr/bin/env bash
set -euo pipefail

export PORT="${PORT:-8080}"
rm -rf Platform/data
zip -r app.zip App/ >/dev/null
./run.sh
