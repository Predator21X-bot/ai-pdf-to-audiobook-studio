from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class VoiceInfo:
    id: str
    name: str
    language: str
    gender: str


@dataclass(frozen=True)
class SynthesizedAudio:
    pcm_bytes: bytes
    sample_rate: int


class TTSProvider(ABC):
    """Abstract interface for local (Kokoro/Piper) and cloud (OpenAI/ElevenLabs) TTS providers."""

    @abstractmethod
    def list_voices(self) -> list[VoiceInfo]:
        raise NotImplementedError

    @abstractmethod
    def synthesize(self, text: str, voice_id: str, speed: float = 1.0) -> SynthesizedAudio:
        raise NotImplementedError

    @abstractmethod
    def healthcheck(self) -> tuple[bool, str]:
        raise NotImplementedError
