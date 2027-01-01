from __future__ import annotations

from pathlib import Path
from typing import Any

from app.providers.tts.base import SynthesizedAudio, TTSProvider, VoiceInfo

DEFAULT_KOKORO_VOICES: list[VoiceInfo] = [
    VoiceInfo(id="af_heart", name="Heart (US Female)", language="en-us", gender="female"),
    VoiceInfo(id="af_bella", name="Bella (US Female)", language="en-us", gender="female"),
    VoiceInfo(id="am_michael", name="Michael (US Male)", language="en-us", gender="male"),
    VoiceInfo(id="am_fenrir", name="Fenrir (US Male)", language="en-us", gender="male"),
    VoiceInfo(id="bf_emma", name="Emma (UK Female)", language="en-gb", gender="female"),
    VoiceInfo(id="bm_george", name="George (UK Male)", language="en-gb", gender="male"),
]

VOICE_LANG_MAP = {v.id: v.language for v in DEFAULT_KOKORO_VOICES}


class KokoroONNXProvider(TTSProvider):
    """Local Kokoro-82M TTS provider backed by kokoro-onnx."""

    def __init__(self, model_path: Path, voices_path: Path) -> None:
        self.model_path = model_path
        self.voices_path = voices_path
        self._engine: Any | None = None

    def _get_engine(self) -> Any:
        if self._engine is not None:
            return self._engine

        try:
            from kokoro_onnx import Kokoro
        except ImportError as exc:
            raise RuntimeError(
                "kokoro-onnx is not installed. Install TTS extras with `uv pip install -e '.[tts]'`."
            ) from exc

        missing = [str(p) for p in (self.model_path, self.voices_path) if not p.exists()]
        if missing:
            raise FileNotFoundError(
                f"Missing Kokoro-82M model files: {', '.join(missing)}. "
                "Download kokoro-v1.0.onnx and voices-v1.0.bin into ./data/models/."
            )

        self._engine = Kokoro(str(self.model_path), str(self.voices_path))
        return self._engine

    def list_voices(self) -> list[VoiceInfo]:
        return list(DEFAULT_KOKORO_VOICES)

    def synthesize(self, text: str, voice_id: str, speed: float = 1.0) -> SynthesizedAudio:
        import numpy as np

        engine = self._get_engine()
        lang = VOICE_LANG_MAP.get(voice_id, "en-us")
        clamped_speed = max(0.5, min(2.0, float(speed)))

        samples, sample_rate = engine.create(
            text,
            voice=voice_id,
            speed=clamped_speed,
            lang=lang,
        )
        clipped = np.clip(samples, -1.0, 1.0)
        pcm_int16 = (clipped * 32767.0).astype("<i2").tobytes()
        return SynthesizedAudio(pcm_bytes=pcm_int16, sample_rate=int(sample_rate))

    def healthcheck(self) -> tuple[bool, str]:
        try:
            import kokoro_onnx  # noqa: F401
        except ImportError:
            return False, "kokoro-onnx package not installed (install with `pip install -e .[tts]`)"

        missing = [str(p) for p in (self.model_path, self.voices_path) if not p.exists()]
        if missing:
            return False, f"kokoro-onnx installed, missing model files: {', '.join(missing)}"
        return True, f"Kokoro-82M ready ({self.model_path.name})"
