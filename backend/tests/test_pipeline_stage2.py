from __future__ import annotations

import math
import struct
from pathlib import Path

from fastapi.testclient import TestClient

from app.api.tts import get_tts_provider
from app.main import app
from app.pipeline.audio import (
    probe_duration_ms,
    stitch_chunks_to_wav,
    synthesize_chapter_audio,
)
from app.pipeline.chunker import ChunkingConfig, chunk_chapter_for_tts, split_sentences
from app.providers.tts.base import SynthesizedAudio, TTSProvider, VoiceInfo


class DeterministicToneTTSProvider(TTSProvider):
    """Generates clean 16-bit PCM sine waves for fast, deterministic Stage 2 tests."""

    def __init__(self, sample_rate: int = 24000, chunk_ms: int = 200) -> None:
        self.sample_rate = sample_rate
        self.chunk_ms = chunk_ms
        self.calls: list[str] = []

    def list_voices(self) -> list[VoiceInfo]:
        return [VoiceInfo(id="af_heart", name="Heart", language="en-us", gender="female")]

    def synthesize(self, text: str, voice_id: str, speed: float = 1.0) -> SynthesizedAudio:
        self.calls.append(text)
        num_frames = int((self.sample_rate * self.chunk_ms) / 1000)
        samples = [
            int(12000 * math.sin(2.0 * math.pi * 440.0 * i / self.sample_rate))
            for i in range(num_frames)
        ]
        pcm = struct.pack(f"<{num_frames}h", *samples)
        return SynthesizedAudio(pcm_bytes=pcm, sample_rate=self.sample_rate)

    def healthcheck(self) -> tuple[bool, str]:
        return True, "deterministic tone stub"


def test_split_sentences_protects_abbreviations() -> None:
    text = "Dr. Smith spoke at St. Jude. Meanwhile, e.g. this stayed intact! Ready?"
    sentences = split_sentences(text)
    assert len(sentences) == 3
    assert sentences[0] == "Dr. Smith spoke at St. Jude."
    assert sentences[1] == "Meanwhile, e.g. this stayed intact!"
    assert sentences[2] == "Ready?"


def test_chunk_chapter_respects_max_chars_and_pause_hierarchy() -> None:
    body = (
        "First sentence of paragraph one. Second sentence of paragraph one.\n\n"
        "Paragraph two has a very long sentence that keeps going with multiple clauses, "
        "carefully checking whether the chunker splits cleanly at clause punctuation; "
        "this ensures Kokoro stays safely below its phoneme limit."
    )
    cfg = ChunkingConfig(
        max_chars=120,
        sentence_pause_ms=300,
        paragraph_pause_ms=700,
        chapter_title_pause_ms=1400,
    )
    chunks = chunk_chapter_for_tts("Chapter 1", body, config=cfg)

    assert chunks[0].is_title is True
    assert chunks[0].pause_after_ms == 1400
    assert all(len(c.text) <= 120 for c in chunks)
    # Last chunk of paragraph 1 gets paragraph pause
    assert any(c.pause_after_ms == 700 for c in chunks[1:])


def test_stitch_chunks_to_wav_produces_exact_duration(tmp_path: Path) -> None:
    tts = DeterministicToneTTSProvider(sample_rate=24000, chunk_ms=200)
    a1 = tts.synthesize("One", "af_heart")
    a2 = tts.synthesize("Two", "af_heart")

    out_wav = tmp_path / "stitched.wav"
    # 200ms + 500ms silence + 200ms = 900ms total
    duration_ms = stitch_chunks_to_wav([(a1, 500), (a2, 500)], out_wav)
    assert duration_ms == 900
    assert probe_duration_ms(out_wav) == 900


def test_synthesize_chapter_resumes_from_checkpoints(tmp_path: Path) -> None:
    tts = DeterministicToneTTSProvider(sample_rate=24000, chunk_ms=150)
    checkpoint_dir = tmp_path / "checkpoints"
    out_wav = tmp_path / "chapter1.wav"

    first_run = synthesize_chapter_audio(
        chapter_title="Chapter 1",
        cleaned_text="Hello world.\n\nSecond paragraph here.",
        tts_provider=tts,
        voice_id="af_heart",
        speed=1.0,
        output_path=out_wav,
        checkpoint_dir=checkpoint_dir,
    )
    assert first_run.output_path.exists()
    assert first_run.chunk_count == 3
    assert len(tts.calls) == 3

    # Re-run with same checkpoint_dir -> 0 new TTS calls!
    tts_resumed = DeterministicToneTTSProvider(sample_rate=24000, chunk_ms=150)
    second_run = synthesize_chapter_audio(
        chapter_title="Chapter 1",
        cleaned_text="Hello world.\n\nSecond paragraph here.",
        tts_provider=tts_resumed,
        voice_id="af_heart",
        speed=1.0,
        output_path=out_wav,
        checkpoint_dir=checkpoint_dir,
    )
    assert second_run.duration_ms == first_run.duration_ms
    assert len(tts_resumed.calls) == 0


def test_tts_preview_endpoint_returns_valid_wav() -> None:
    stub = DeterministicToneTTSProvider(sample_rate=24000, chunk_ms=250)
    app.dependency_overrides[get_tts_provider] = lambda: stub
    try:
        client = TestClient(app)
        resp = client.post(
            "/api/tts/preview",
            json={"text": "Welcome to Audiobook Studio.", "voice_id": "af_heart", "speed": 1.0},
        )
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "audio/wav"
        assert resp.content.startswith(b"RIFF")
    finally:
        app.dependency_overrides.clear()
