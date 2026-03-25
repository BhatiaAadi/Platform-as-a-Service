#!/usr/bin/env bash
set -euo pipefail

MONGO_CONTAINER_NAME="inboxpilot-mongo"
MONGO_IMAGE="mongo:7"

if ! docker info >/dev/null 2>&1; then
	echo "Docker is required to start MongoDB. Please start Docker Desktop and retry."
	exit 1
fi

if docker ps --format '{{.Names}}' | grep -q "^${MONGO_CONTAINER_NAME}$"; then
	echo "MongoDB container ${MONGO_CONTAINER_NAME} is already running"
elif docker ps -a --format '{{.Names}}' | grep -q "^${MONGO_CONTAINER_NAME}$"; then
	echo "Starting existing MongoDB container ${MONGO_CONTAINER_NAME}"
	docker start "${MONGO_CONTAINER_NAME}" >/dev/null
else
	echo "Creating and starting MongoDB container ${MONGO_CONTAINER_NAME}"
	docker run -d --name "${MONGO_CONTAINER_NAME}" -p 27017:27017 "${MONGO_IMAGE}" >/dev/null
fi

export MONGODB_URI="${MONGODB_URI:-mongodb://localhost:27017}"

if [ ! -d ".venv" ]; then
	python3 -m venv .venv
fi

. .venv/bin/activate
pip install -r Platform/requirements.txt
python Platform/platform_service.py
