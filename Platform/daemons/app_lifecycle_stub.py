"""Application lifecycle placeholder on a worker VM (non-dying process)."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from platform_sdk.telemetry import emit_telemetry


def main() -> None:
    node = os.getenv("PLATFORM_APP_NODE_ID", "app-lifecycle")
    while True:
        emit_telemetry(
            component_type="Worker",
            tenant_id="system",
            node_id=node,
            service="app.lifecycle",
            status="heartbeat",
            message="application lifecycle supervisor alive",
        )
        time.sleep(float(os.getenv("PLATFORM_APP_HEARTBEAT_S", "12")))


if __name__ == "__main__":
    main()
