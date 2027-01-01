from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class LLMResponse:
    text: str
    model: str


class LLMProvider(ABC):
    """Abstract interface for local (Ollama) and cloud (OpenAI/Gemini) LLM providers."""

    @abstractmethod
    def complete(self, system_prompt: str, user_prompt: str, temperature: float = 0.0) -> LLMResponse:
        raise NotImplementedError

    @abstractmethod
    def healthcheck(self) -> tuple[bool, str]:
        raise NotImplementedError
