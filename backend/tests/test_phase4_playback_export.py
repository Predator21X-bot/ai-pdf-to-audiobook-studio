from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.playback import parse_range_header, stream_file_range
from app.api.tts import get_tts_provider
from app.main import app
from app.pipeline.exporter import ChapterExportItem, build_ffmetadata, export_mp3_zip
from tests.test_pipeline_stage2 import DeterministicToneTTSProvider


def test_build_ffmetadata_generates_cumulative_chapters_and_escapes_chars() -> None:
    items = [
        ChapterExportItem(order_index=0, title="Ch 1: A=B; #1", audio_path=Path("c1.m4a"), duration_ms=12000),
        ChapterExportItem(order_index=1, title="Ch 2: Ending", audio_path=Path("c2.m4a"), duration_ms=8500),
    ]
    meta = build_ffmetadata("My Book", "Ada", "af_heart", items)

    assert meta.startswith(";FFMETADATA1\n")
    assert "title=My Book" in meta
    assert "artist=Ada" in meta
    assert "START=0\nEND=12000\ntitle=Ch 1: A\\=B\\; \\#1" in meta
    assert "START=12000\nEND=20500\ntitle=Ch 2: Ending" in meta


def test_export_mp3_zip_creates_numbered_archive(tmp_path: Path) -> None:
    c1 = tmp_path / "c1.wav"
    c2 = tmp_path / "c2.wav"
    c1.write_bytes(b"RIFF0000WAVEfmt ")
    c2.write_bytes(b"RIFF0000WAVEfmt ")

    items = [
        ChapterExportItem(order_index=0, title="Introduction", audio_path=c1, duration_ms=1000),
        ChapterExportItem(order_index=1, title="Deep Dive", audio_path=c2, duration_ms=2000),
    ]
    out_zip = tmp_path / "book.zip"
    export_mp3_zip("Handbook", "Ada", items, out_zip)

    assert out_zip.exists()
    with zipfile.ZipFile(out_zip, "r") as zf:
        names = zf.namelist()
        assert len(names) == 2
        assert names[0].startswith("01 - Introduction")
        assert names[1].startswith("02 - Deep Dive")


def test_parse_range_header_and_stream_file_range(tmp_path: Path) -> None:
    sample = tmp_path / "audio.bin"
    payload = bytes(range(256))
    sample.write_bytes(payload)

    assert parse_range_header("bytes=0-99", 256) == (0, 99)
    assert parse_range_header("bytes=200-", 256) == (200, 255)
    assert parse_range_header("bytes=-16", 256) == (240, 255)

    resp_206 = stream_file_range(sample, "bytes=10-19", media_type="audio/wav")
    assert resp_206.status_code == 206
    assert resp_206.headers["Content-Range"] == "bytes 10-19/256"
    assert resp_206.headers["Content-Length"] == "10"

    with pytest.raises(HTTPException) as exc_info:
        stream_file_range(sample, "bytes=500-600")
    assert exc_info.value.status_code == 416


def test_stateless_synthesize_chapter_endpoint_returns_audio_and_duration() -> None:
    stub = DeterministicToneTTSProvider(sample_rate=24000, chunk_ms=150)
    app.dependency_overrides[get_tts_provider] = lambda: stub
    try:
        client = TestClient(app)
        resp = client.post(
            "/api/pipeline/synthesize-chapter",
            json={
                "chapter_title": "Part 1",
                "cleaned_text": "Sorting algorithms organize data efficiently.",
                "voice_id": "af_heart",
                "speed": 1.0,
            },
        )
        assert resp.status_code == 200
        assert int(resp.headers["X-Duration-Ms"]) > 0
        assert len(resp.content) > 44
    finally:
        app.dependency_overrides.clear()
