from __future__ import annotations

from abc import ABC, abstractmethod


class BaseModelProvider(ABC):
    name: str

    @abstractmethod
    def generate(self, prompt: str) -> str:
        raise NotImplementedError
