from __future__ import annotations

import subprocess
from pathlib import Path

from fastapi import HTTPException

from .config import LOGS_DIR


def run_cmd(command: list[str], cwd: Path | None, log_file: Path) -> str:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as handle:
        handle.write("$ " + " ".join(command) + "\n")
        process = subprocess.Popen(
            command,
            cwd=str(cwd) if cwd else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        lines: list[str] = []
        if process.stdout:
            for line in process.stdout:
                handle.write(line)
                lines.append(line)
        code = process.wait()

    output = "".join(lines).strip()
    if code != 0:
        raise HTTPException(status_code=500, detail=output or "Command failed")
    return output


def run_compose(
    app_root: Path,
    project_name: str,
    args: list[str],
    log_file: Path,
    compose_file: Path,
) -> str:
    return run_cmd(
        ["docker", "compose", "-f", str(compose_file), "--project-name", project_name] + args,
        cwd=app_root,
        log_file=log_file,
    )
