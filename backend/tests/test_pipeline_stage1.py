from __future__ import annotations

from pathlib import Path

import fitz
from fastapi.testclient import TestClient

from app.db.models import SectionType
from app.main import app
from app.pipeline.chapters import detect_chapters
from app.pipeline.cleaner import (
    CleaningOptions,
    clean_chapter_text,
    deterministic_clean,
    score_paragraph_anomaly,
    verify_fidelity,
)
from app.pipeline.extractor import extract_pdf
from app.pipeline.prepare import run_stage1_pipeline
from app.providers.llm.base import LLMProvider, LLMResponse
from app.providers.ocr.base import OCRProvider


class StubLLMProvider(LLMProvider):
    def __init__(self, reply_text: str) -> None:
        self.reply_text = reply_text
        self.calls = 0

    def complete(self, system_prompt: str, user_prompt: str, temperature: float = 0.0) -> LLMResponse:
        self.calls += 1
        return LLMResponse(text=self.reply_text, model="stub-local")

    def healthcheck(self) -> tuple[bool, str]:
        return True, "stub"


class StubOCRProvider(OCRProvider):
    def extract_text_from_image(self, image_bytes: bytes) -> str:
        return "Recovered text from scanned page via OCR."


def _build_sample_book_pdf(path: Path, with_outline: bool = True) -> Path:
    doc = fitz.open()
    doc.set_metadata({"title": "The Distributed Systems Handbook", "author": "Ada Lovelace"})

    pages_content = [
        ("Copyright", "Copyright 2026 Ada Lovelace. All rights reserved.", 1),
        (
            "Chapter 1: Foundations",
            (
                "Distributed systems enable communi-\ncation across nodes [1, 2].\n"
                "Modern architectures rely on clean\nabstractions and efficient pipelines."
            ),
            2,
        ),
        (
            "Chapter 2: Reliability",
            (
                "Checkpointing lets long audio jobs resume cleanly.\n"
                "See https://example.com/docs for reference notes."
            ),
            3,
        ),
        ("Index", "Consistency, 12. Fault tolerance, 24. Replication, 31.", 4),
    ]

    for heading, body, page_num in pages_content:
        page = doc.new_page(width=595, height=842)
        # Repeating running header (top 5%)
        page.insert_text((72, 36), "The Distributed Systems Handbook", fontsize=9)
        # Large heading
        page.insert_text((72, 120), heading, fontsize=20)
        # Body text
        page.insert_text((72, 180), body, fontsize=11)
        # Footer page number (bottom 5%)
        page.insert_text((290, 810), str(page_num), fontsize=9)

    if with_outline:
        doc.set_toc(
            [
                [1, "Copyright", 1],
                [1, "Chapter 1: Foundations", 2],
                [1, "Chapter 2: Reliability", 3],
                [1, "Index", 4],
            ]
        )

    doc.save(path)
    doc.close()
    return path


def test_extractor_strips_headers_footers_and_extracts_outline(tmp_path: Path) -> None:
    pdf_path = _build_sample_book_pdf(tmp_path / "book.pdf", with_outline=True)
    extracted = extract_pdf(pdf_path)

    assert extracted.title == "The Distributed Systems Handbook"
    assert extracted.author == "Ada Lovelace"
    assert extracted.page_count == 4
    assert extracted.cover_image_bytes is not None
    assert len(extracted.outline) == 4
    assert extracted.stripped_header_footer_blocks >= 6

    all_text = "\n".join(blk.text for p in extracted.pages for blk in p.blocks)
    assert "The Distributed Systems Handbook" not in all_text


def test_extractor_quality_gate_routes_image_only_page_to_ocr(tmp_path: Path) -> None:
    pdf_path = tmp_path / "scanned.pdf"
    doc = fitz.open()
    page = doc.new_page(width=300, height=300)
    # Insert a small valid 1x1 PNG image so page has an image and zero text
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 10, 10), False)
    pix.clear_with(255)
    page.insert_image(fitz.Rect(10, 10, 100, 100), stream=pix.tobytes("png"))
    doc.save(pdf_path)
    doc.close()

    # Without OCR provider -> flagged as ocr_needed
    without_ocr = extract_pdf(pdf_path, ocr_provider=None)
    assert without_ocr.ocr_needed_pages == [1]
    assert without_ocr.ocr_pages == []

    # With OCR provider -> recovered via OCRProvider
    with_ocr = extract_pdf(pdf_path, ocr_provider=StubOCRProvider())
    assert with_ocr.ocr_pages == [1]
    assert with_ocr.ocr_needed_pages == []
    assert "Recovered text from scanned page" in with_ocr.pages[0].blocks[0].text


def test_deterministic_clean_fixes_ligatures_hyphens_citations_and_urls() -> None:
    raw = (
        "This ef\ufb01cient communi-\ncation model works across\nmultiple lines [1, 2].\n\n"
        "Visit https://example.org/spec for more details."
    )
    cleaned = deterministic_clean(raw)
    assert "efficient communication model works across multiple lines." in cleaned
    assert "[1, 2]" not in cleaned
    assert "https://example.org/spec" not in cleaned
    assert "\n\n" in cleaned


def test_fidelity_guardrail_accepts_minimal_repair_and_reverts_paraphrase() -> None:
    noisy = "The|quick|brown fox jumped over the lazy dog in the quiet|forest."
    assert score_paragraph_anomaly(noisy) >= 0.35

    # Case 1: Faithful repair passes guardrail
    faithful = "The quick brown fox jumped over the lazy dog in the quiet forest."
    good_llm = StubLLMProvider(faithful)
    cleaned_ok, report_ok = clean_chapter_text(noisy, llm_provider=good_llm)
    assert cleaned_ok == faithful
    assert report_ok.llm_repaired_paragraphs == 1
    assert report_ok.fidelity_reverts == 0

    # Case 2: Paraphrasing / summarizing LLM is caught and reverted to Pass 1
    hallucinated = "A fox jumped over a dog."
    bad_llm = StubLLMProvider(hallucinated)
    cleaned_reverted, report_bad = clean_chapter_text(noisy, llm_provider=bad_llm)
    assert cleaned_reverted == noisy
    assert report_bad.fidelity_reverts == 1
    assert report_bad.llm_repaired_paragraphs == 0
    assert not verify_fidelity(noisy, hallucinated).passed


def test_chapter_detection_outline_typography_and_front_back_matter(tmp_path: Path) -> None:
    # With outline
    pdf_outline = _build_sample_book_pdf(tmp_path / "outline.pdf", with_outline=True)
    chapters = detect_chapters(extract_pdf(pdf_outline))
    assert len(chapters) == 4
    assert chapters[0].section_type == SectionType.FRONT_MATTER
    assert chapters[0].is_enabled is False
    assert chapters[1].section_type == SectionType.BODY_CHAPTER
    assert chapters[1].is_enabled is True
    assert chapters[3].section_type == SectionType.BACK_MATTER
    assert chapters[3].is_enabled is False

    # Without outline -> falls back to Tier 2 Typography + Regex
    pdf_no_outline = _build_sample_book_pdf(tmp_path / "no_outline.pdf", with_outline=False)
    chapters_typo = detect_chapters(extract_pdf(pdf_no_outline))
    assert len(chapters_typo) == 4
    assert chapters_typo[1].title == "Chapter 1: Foundations"
    assert chapters_typo[2].title == "Chapter 2: Reliability"


def test_stage1_pipeline_and_analyze_api_end_to_end(tmp_path: Path) -> None:
    pdf_path = _build_sample_book_pdf(tmp_path / "e2e.pdf", with_outline=True)
    result = run_stage1_pipeline(
        pdf_path,
        llm_provider=None,
        cleaning_options=CleaningOptions(enable_ai_repair=False),
    )
    assert result.page_count == 4
    assert len(result.chapters) == 4
    assert "communication across nodes." in result.chapters[1].cleaned_text
    assert "[1, 2]" not in result.chapters[1].cleaned_text
    assert "https://example.com/docs" not in result.chapters[2].cleaned_text

    # Test stateless Swagger-friendly endpoint
    client = TestClient(app)
    with pdf_path.open("rb") as fh:
        resp = client.post(
            "/api/pipeline/analyze",
            files={"file": ("e2e.pdf", fh, "application/pdf")},
            data={"enable_ai_repair": "false"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["title"] == "The Distributed Systems Handbook"
    assert len(body["chapters"]) == 4
    assert body["chapters"][0]["is_enabled"] is False
    assert body["chapters"][1]["is_enabled"] is True
