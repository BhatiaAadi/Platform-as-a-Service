#!/usr/bin/env bash
set -euo pipefail

if [ ! -d ".venv" ]; then
	python3 -m venv .venv
fi

. .venv/bin/activate
pip install -e .
pip install -r Platform/requirements.txt
python -m Platform.platform_service
