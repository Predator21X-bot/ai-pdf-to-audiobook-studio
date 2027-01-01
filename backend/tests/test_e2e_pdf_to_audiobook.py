from __future__ import annotations

import zipfile
from pathlib import Path

from app.pipeline.audio import synthesize_chapter_audio
from app.pipeline.cleaner import CleaningOptions
from app.pipeline.exporter import ChapterExportItem, build_ffmetadata, export_mp3_zip
from app.pipeline.prepare import run_stage1_pipeline
from tests.test_pipeline_stage1 import _build_sample_book_pdf
from tests.test_pipeline_stage2 import DeterministicToneTTSProvider


def test_full_pdf_to_audiobook_pipeline_end_to_end(tmp_path: Path) -> None:
    """End-to-end integration test: PDF -> Stage 1 Clean/Chapters -> Stage 2 TTS -> Audiobook Export."""
    pdf_path = _build_sample_book_pdf(tmp_path / "distributed_systems.pdf", with_outline=True)

    # Stage 1: Layout extraction, header/footer strip, chapter detection, 3-pass cleaning
    prepared = run_stage1_pipeline(
        pdf_path=pdf_path,
        llm_provider=None,
        cleaning_options=CleaningOptions(enable_ai_repair=False),
        fallback_title="Distributed Systems",
    )
    enabled_chapters = [ch for ch in prepared.chapters if ch.is_enabled]
    assert len(enabled_chapters) == 2  # Copyright & Index auto-excluded

    # Stage 2: Chunked TTS synthesis & audio stitching per enabled chapter
    tts = DeterministicToneTTSProvider(sample_rate=24000, chunk_ms=120)
    export_items: list[ChapterExportItem] = []

    for ch in enabled_chapters:
        out_audio = tmp_path / "chapters" / f"ch_{ch.order_index}.wav"
        res = synthesize_chapter_audio(
            chapter_title=ch.title,
            cleaned_text=ch.cleaned_text,
            tts_provider=tts,
            voice_id="af_heart",
            speed=1.0,
            output_path=out_audio,
            checkpoint_dir=tmp_path / "checkpoints" / f"ch_{ch.order_index}",
        )
        assert res.output_path.exists()
        assert res.duration_ms > 0
        export_items.append(
            ChapterExportItem(
                order_index=ch.order_index,
                title=ch.title,
                audio_path=res.output_path,
                duration_ms=res.duration_ms,
            )
        )

    # Stage 3: FFMETADATA1 chapter markers & ZIP audiobook package
    meta = build_ffmetadata(prepared.title, prepared.author, "af_heart", export_items)
    assert meta.count("[CHAPTER]") == 2

    out_zip = tmp_path / "exports" / "distributed_systems.zip"
    export_mp3_zip(prepared.title, prepared.author, export_items, out_zip)
    assert out_zip.exists()

    with zipfile.ZipFile(out_zip, "r") as zf:
        assert len(zf.namelist()) == 2
