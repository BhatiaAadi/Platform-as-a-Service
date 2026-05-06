"""Docker-backed VM manager.

Each ``WorkerNode`` that receives a deployment spawns a real Docker container
visible in ``docker ps``.  The containers run ``vm_worker_entry.py`` — a
heartbeat loop that logs which components the VM is hosting.

If Docker is unavailable the manager degrades gracefully (no containers,
no errors) so the in-process simulation still works.
"""

from __future__ import annotations

import json
import logging
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

IMAGE_NAME = "inboxpilot-worker-vm"
LABEL_PREFIX = "inboxpilot"
REPO_ROOT = Path(__file__).resolve().parents[1]


@dataclass(slots=True)
class VMInfo:
    container_id: str
    container_name: str
    worker_id: str
    tenant_id: str
    app_id: str
    components: list[dict[str, str]] = field(default_factory=list)


def _run(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, capture_output=True, text=True, timeout=60, **kwargs)


def _docker_available() -> bool:
    try:
        r = _run(["docker", "info"])
        return r.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _image_exists() -> bool:
    r = _run(["docker", "image", "inspect", IMAGE_NAME])
    return r.returncode == 0


def build_vm_image(*, force: bool = False) -> bool:
    """Build the worker-VM image from ``Platform/Dockerfile.vm``.

    Returns True if the image is ready, False if Docker is not available.
    """
    if not _docker_available():
        log.warning("Docker not available — VM containers will not be created")
        return False
    if not force and _image_exists():
        return True
    log.info("Building worker-VM Docker image '%s' …", IMAGE_NAME)
    r = _run(
        [
            "docker", "build",
            "-f", str(REPO_ROOT / "Platform" / "Dockerfile.vm"),
            "-t", IMAGE_NAME,
            str(REPO_ROOT),
        ],
    )
    if r.returncode != 0:
        log.error("docker build failed: %s", r.stderr)
        return False
    return True


def start_vm(
    *,
    worker_id: str,
    tenant_id: str,
    app_id: str,
    components: list[dict[str, str]],
) -> VMInfo | None:
    """Start a Docker container representing a worker VM.

    Returns ``VMInfo`` on success, ``None`` if Docker is unavailable.
    """
    if not _docker_available():
        return None

    build_vm_image()

    container_name = f"inboxpilot-vm-{worker_id}-{tenant_id}"

    # Remove stale container with the same name (if any)
    _run(["docker", "rm", "-f", container_name])

    components_json = json.dumps(components)
    r = _run([
        "docker", "run", "-d",
        "--name", container_name,
        "--label", f"{LABEL_PREFIX}.role=worker-vm",
        "--label", f"{LABEL_PREFIX}.worker_id={worker_id}",
        "--label", f"{LABEL_PREFIX}.tenant_id={tenant_id}",
        "--label", f"{LABEL_PREFIX}.app_id={app_id}",
        "-e", f"WORKER_ID={worker_id}",
        "-e", f"TENANT_ID={tenant_id}",
        "-e", f"APP_ID={app_id}",
        "-e", f"COMPONENTS={components_json}",
        IMAGE_NAME,
    ])
    if r.returncode != 0:
        log.error("docker run failed for %s: %s", container_name, r.stderr)
        return None

    container_id = r.stdout.strip()[:12]
    log.info("Started VM container %s (%s)", container_name, container_id)
    return VMInfo(
        container_id=container_id,
        container_name=container_name,
        worker_id=worker_id,
        tenant_id=tenant_id,
        app_id=app_id,
        components=components,
    )


def stop_vm(container_name: str) -> bool:
    """Stop and remove a VM container."""
    r = _run(["docker", "rm", "-f", container_name])
    if r.returncode == 0:
        log.info("Stopped VM container %s", container_name)
        return True
    log.warning("Failed to stop VM container %s: %s", container_name, r.stderr)
    return False


def list_vms() -> list[dict[str, str]]:
    """List all running inboxpilot worker-VM containers."""
    if not _docker_available():
        return []
    r = _run([
        "docker", "ps",
        "--filter", f"label={LABEL_PREFIX}.role=worker-vm",
        "--format", '{"container_id":"{{.ID}}","name":"{{.Names}}","status":"{{.Status}}","image":"{{.Image}}"}',
    ])
    if r.returncode != 0:
        return []
    results: list[dict[str, str]] = []
    for line in r.stdout.strip().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            results.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return results


def stop_all_vms() -> int:
    """Stop all inboxpilot worker-VM containers. Returns count stopped."""
    vms = list_vms()
    count = 0
    for vm in vms:
        if stop_vm(vm["name"]):
            count += 1
    return count
