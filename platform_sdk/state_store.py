from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _safe_token(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_.-]+", "-", value.strip())
    compact = "-".join(part for part in cleaned.split("-") if part)
    return compact or "default"


class NamespacedStateStore:
    def __init__(
        self,
        tenant_id: str,
        *,
        root: str | os.PathLike[str] | None = None,
    ) -> None:
        configured = os.getenv("PLATFORM_STATE_DIR", "").strip()
        base_root = Path(root) if root is not None else Path(configured) if configured else _repo_root() / "Platform" / "data" / "state"
        self._tenant_id = _safe_token(tenant_id or "system")
        self._root = base_root / self._tenant_id
        self._root.mkdir(parents=True, exist_ok=True)

    @property
    def tenant_id(self) -> str:
        return self._tenant_id

    def namespace_name(self, name: str) -> str:
        return f"{self._tenant_id}.{_safe_token(name)}"

    def file_path(self, name: str) -> Path:
        return self._root / f"{_safe_token(name)}.json"

    def read(self, name: str, default: Any = None) -> Any:
        path = self.file_path(name)
        if not path.exists():
            return default
        return json.loads(path.read_text(encoding="utf-8"))

    def write(self, name: str, value: Any) -> Path:
        path = self.file_path(name)
        path.write_text(json.dumps(value, indent=2), encoding="utf-8")
        return path

    def append(self, name: str, value: Any) -> list[Any]:
        items = self.read(name, default=[])
        if not isinstance(items, list):
            items = [items]
        items.append(value)
        self.write(name, items)
        return items
