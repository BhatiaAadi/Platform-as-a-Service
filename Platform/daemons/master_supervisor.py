"""Supervisor: keeps infra dependencies up and runs the HTTP control plane.

``build.sh`` should exec this module (or run it under systemd). It spawns:
  - optional VM / app lifecycle heartbeat stubs (visible in ``ps aux``)
  - uvicorn for :mod:`Platform.platform_service`

This replaces a one-shot shell-only bootstrap for local development.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _child_env() -> dict[str, str]:
    env = os.environ.copy()
    roots = [str(ROOT), str(ROOT / "App")]
    existing = env.get("PYTHONPATH", "")
    if existing:
        env["PYTHONPATH"] = os.pathsep.join(roots + [existing])
    else:
        env["PYTHONPATH"] = os.pathsep.join(roots)
    env.setdefault("PORT", "8080")
    return env


def main() -> None:
    env = _child_env()
    children: list[subprocess.Popen[bytes]] = []

    if os.getenv("PLATFORM_SPAWN_LIFECYCLE_STUBS", "1") == "1":
        children.append(
            subprocess.Popen(
                [sys.executable, "-m", "Platform.daemons.vm_lifecycle_stub"],
                cwd=str(ROOT),
                env=env,
            )
        )
        children.append(
            subprocess.Popen(
                [sys.executable, "-m", "Platform.daemons.app_lifecycle_stub"],
                cwd=str(ROOT),
                env=env,
            )
        )

    port = env.get("PORT", "8080")
    uvicorn_cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "Platform.platform_service:app",
        "--host",
        "0.0.0.0",
        "--port",
        str(port),
    ]
    web = subprocess.Popen(uvicorn_cmd, cwd=str(ROOT), env=env)
    children.append(web)

    def _shutdown(_sig: int | None = None, _frame: object | None = None) -> None:
        for proc in children:
            if proc.poll() is None:
                proc.terminate()
        deadline = time.time() + 8
        for proc in children:
            while proc.poll() is None and time.time() < deadline:
                time.sleep(0.1)
            if proc.poll() is None:
                proc.kill()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    try:
        while True:
            if web.poll() is not None:
                code = web.returncode
                raise SystemExit(code if code is not None else 1)
            time.sleep(1)
    finally:
        _shutdown()


if __name__ == "__main__":
    main()
