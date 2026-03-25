from __future__ import annotations

import os
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
UPLOADS_DIR = DATA_DIR / "uploads"
DEPLOYMENTS_DIR = DATA_DIR / "deployments"
RUNTIME_DIR = DATA_DIR / "runtime"
LOGS_DIR = DATA_DIR / "logs"
ACTIVE_FILE = DATA_DIR / "active.json"
CURRENT_FILE = DATA_DIR / "current.json"
STATUS_FILE = DATA_DIR / "status.json"

MONGO_URI = os.getenv("MONGODB_URI", "mongodb://localhost:27017")
MONGO_DB = os.getenv("PLATFORM_DB", "platform_repo")

REQUIRED_COMPONENT_IDS = {
    "orchestrator",
    "classify",
    "fetch",
    "respond",
    "calendar",
    "imap",
    "draft",
}
