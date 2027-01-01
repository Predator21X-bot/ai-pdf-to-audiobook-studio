from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from app.db.models import SectionType
from app.pipeline.chapters import detect_chapters
from app.pipeline.cleaner import CleaningOptions, CleaningReport, clean_chapter_text
from app.pipeline.extractor import extract_pdf
from app.providers.llm.base import LLMProvider
from app.providers.ocr.base import OCRProvider

ProgressCallback = Callable[[str, float, str], None]


@dataclass
class PreparedChapter:
    order_index: int
    title: str
    section_type: SectionType
    is_enabled: bool
    start_page: int
    end_page: int
    raw_text: str
    cleaned_text: str
    cleaning_report: CleaningReport
    has_ocr_pages: bool = False


@dataclass
class PreparedBookResult:
    title: str
    author: str | None
    page_count: int
    cover_image_bytes: bytes | None
    stripped_header_footer_blocks: int
    ocr_pages: list[int] = field(default_factory=list)
    ocr_needed_pages: list[int] = field(default_factory=list)
    chapters: list[PreparedChapter] = field(default_factory=list)


def run_stage1_pipeline(
    pdf_path: Path,
    llm_provider: LLMProvider | None = None,
    ocr_provider: OCRProvider | None = None,
    cleaning_options: CleaningOptions | None = None,
    progress_cb: ProgressCallback | None = None,
    fallback_title: str | None = None,
) -> PreparedBookResult:
    """Execute complete Stage 1: Layout Extraction -> Chapter Detection -> 3-Pass Cleaning."""

    def _emit(stage: str, pct: float, msg: str) -> None:
        if progress_cb is not None:
            progress_cb(stage, pct, msg)

    _emit("extracting_pdf", 5.0, "Extracting layout blocks and checking page quality")
    extracted = extract_pdf(
        pdf_path,
        ocr_provider=ocr_provider,
        render_cover=True,
        fallback_title=fallback_title,
    )

    _emit("detecting_chapters", 25.0, f"Detecting chapters across {extracted.page_count} pages")
    detected = detect_chapters(extracted, llm_provider=llm_provider)

    prepared_chapters: list[PreparedChapter] = []
    total = max(1, len(detected))

    for idx, ch in enumerate(detected):
        pct = 35.0 + (idx / total) * 60.0
        _emit("cleaning_chapters", pct, f"Cleaning chapter {idx + 1}/{total}: {ch.title}")
        cleaned_text, report = clean_chapter_text(
            ch.raw_text,
            llm_provider=llm_provider,
            options=cleaning_options,
            from_ocr=ch.has_ocr_pages,
        )
        prepared_chapters.append(
            PreparedChapter(
                order_index=ch.order_index,
                title=ch.title,
                section_type=ch.section_type,
                is_enabled=ch.is_enabled,
                start_page=ch.start_page,
                end_page=ch.end_page,
                raw_text=ch.raw_text,
                cleaned_text=cleaned_text,
                cleaning_report=report,
                has_ocr_pages=ch.has_ocr_pages,
            )
        )

    _emit("stage1_complete", 100.0, f"Prepared {len(prepared_chapters)} chapters for Studio review")

    return PreparedBookResult(
        title=extracted.title,
        author=extracted.author,
        page_count=extracted.page_count,
        cover_image_bytes=extracted.cover_image_bytes,
        stripped_header_footer_blocks=extracted.stripped_header_footer_blocks,
        ocr_pages=extracted.ocr_pages,
        ocr_needed_pages=extracted.ocr_needed_pages,
        chapters=prepared_chapters,
    )
