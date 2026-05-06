from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from platform_sdk.telemetry import read_telemetry


def _format_line(item: dict[str, Any]) -> str:
    payload = item.get("payload") or {}
    payload_blob = f" payload={json.dumps(payload, ensure_ascii=True, sort_keys=True)}" if payload else ""
    return (
        f"{item.get('timestamp', '')} "
        f"[{item.get('component_type', '')}] "
        f"tenant={item.get('tenant_id', '')} "
        f"node={item.get('node_id', '')} "
        f"service={item.get('service', '')} "
        f"status={item.get('status', '')} "
        f"message={item.get('message', '')}{payload_blob}"
    )


def stream_events(args: argparse.Namespace) -> None:
    seen = 0
    while True:
        items = read_telemetry(
            tenant_id=args.tenant_id,
            node_id=args.node_id,
            component_type=args.component_type,
            service=args.service,
            status=args.status,
            limit=args.limit,
        )
        if len(items) > seen:
            new_items = items[seen:]
            for item in new_items:
                print(json.dumps(item, ensure_ascii=True, sort_keys=True) if args.json else _format_line(item))
            seen = len(items)
        if not args.follow:
            break
        time.sleep(args.poll_interval)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Stream or filter platform telemetry")
    parser.add_argument("--tenant-id", default=None)
    parser.add_argument("--node-id", default=None)
    parser.add_argument("--component-type", default=None)
    parser.add_argument("--service", default=None)
    parser.add_argument("--status", default=None)
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--follow", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--poll-interval", type=float, default=0.5)
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    stream_events(args)


if __name__ == "__main__":
    main()
