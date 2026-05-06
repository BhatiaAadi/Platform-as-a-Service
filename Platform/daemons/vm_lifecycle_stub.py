"""VM lifecycle placeholder: a non-dying process the supervisor can co-launch.

A future implementation would own VM images and teardown; for now it heartbeats telemetry.
"""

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
    node = os.getenv("PLATFORM_VM_NODE_ID", "vm-lifecycle")
    while True:
        emit_telemetry(
            component_type="Worker",
            tenant_id="system",
            node_id=node,
            service="vm.lifecycle",
            status="heartbeat",
            message="vm lifecycle supervisor alive",
        )
        time.sleep(float(os.getenv("PLATFORM_VM_HEARTBEAT_S", "15")))


if __name__ == "__main__":
    main()
