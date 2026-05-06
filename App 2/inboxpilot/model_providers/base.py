from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class BaseModelProvider(ABC):
    name: str

    @abstractmethod
    def generate(self, prompt: str, *, context: dict[str, Any] | None = None) -> str:
        raise NotImplementedError
