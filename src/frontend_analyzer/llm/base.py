from __future__ import annotations

from abc import ABC, abstractmethod


class LLMProvider(ABC):
    @abstractmethod
    def complete(self, prompt: str) -> str:
        """Return model output as text. The prompt requires strict JSON output."""
        raise NotImplementedError
