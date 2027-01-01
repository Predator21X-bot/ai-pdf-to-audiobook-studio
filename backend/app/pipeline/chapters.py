from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass

from app.db.models import SectionType
from app.pipeline.extractor import ExtractedDocument, ExtractedPage
from app.providers.llm.base import LLMProvider

CHAPTER_PATTERN_RE = re.compile(
    r"^(?:chapter\s+(?:\d+|[ivxlcdm]+|one|two|three|four|five|six|seven|eight|nine|ten)\b"
    r"|part\s+(?:\d+|[ivxlcdm]+)\b"
    r"|prologue\b|epilogue\b|introduction\b|preface\b|foreword\b|afterword\b"
    r"|conclusion\b|appendix\b|acknowledgments?\b|table\s+of\s+contents\b|contents\b"
    r"|copyright\b|dedication\b|index\b|references\b|bibliography\b)",
    re.IGNORECASE,
)

FRONT_MATTER_KEYWORDS = (
    "cover",
    "title page",
    "copyright",
    "dedication",
    "table of contents",
    "contents",
    "praise for",
    "also by",
    "list of figures",
    "list of tables",
    "half title",
)

BACK_MATTER_KEYWORDS = (
    "index",
    "references",
    "bibliography",
    "works cited",
    "endnotes",
    "footnotes",
    "notes",
    "glossary",
    "about the author",
    "colophon",
    "credits",
)

CLASSIFY_SYSTEM_PROMPT = """You classify book section headings into one of three categories:
- FRONT_MATTER (title page, copyright, dedication, table of contents, praise, list of figures)
- BACK_MATTER (index, bibliography, references, endnotes, glossary, about the author, colophon)
- BODY_CHAPTER (prologue, preface, introduction, numbered/titled chapters, parts, epilogue, conclusion, appendix)

Return ONLY a JSON array of objects: [{"index": 0, "section_type": "BODY_CHAPTER"}, ...]. No extra text."""


@dataclass
class DetectedChapter:
    order_index: int
    title: str
    section_type: SectionType
    is_enabled: bool
    start_page: int
    end_page: int
    raw_text: str
    has_ocr_pages: bool = False


def _deterministic_classify_heading(title: str) -> SectionType:
    lower = title.strip().lower()
    for kw in FRONT_MATTER_KEYWORDS:
        if kw in lower:
            return SectionType.FRONT_MATTER
    for kw in BACK_MATTER_KEYWORDS:
        if kw in lower:
            return SectionType.BACK_MATTER
    return SectionType.BODY_CHAPTER


def _classify_headings_with_llm(
    titles: list[str],
    llm_provider: LLMProvider | None,
) -> list[SectionType]:
    """Tier 3: Lightweight LLM classification on heading list only (~1-2 KB), with deterministic fallback."""
    fallback = [_deterministic_classify_heading(t) for t in titles]
    if not titles or llm_provider is None:
        return fallback

    payload = json.dumps([{"index": i, "title": t} for i, t in enumerate(titles)])
    try:
        response = llm_provider.complete(
            system_prompt=CLASSIFY_SYSTEM_PROMPT,
            user_prompt=payload,
            temperature=0.0,
        )
        raw = response.text.strip()
        start = raw.find("[")
        end = raw.rfind("]")
        if start == -1 or end == -1:
            return fallback
        parsed = json.loads(raw[start : end + 1])
        result = list(fallback)
        for item in parsed:
            idx = int(item["index"])
            stype = SectionType(item["section_type"])
            if 0 <= idx < len(result):
                result[idx] = stype
        return result
    except (ValueError, KeyError, TypeError, OSError, RuntimeError):
        return fallback


def _compute_body_font_size(pages: list[ExtractedPage]) -> float:
    """Statistical mode of font size weighted by character count."""
    weights: Counter[float] = Counter()
    for page in pages:
        for blk in page.blocks:
            rounded = round(blk.font_size * 2) / 2.0  # 0.5pt buckets
            weights[rounded] += len(blk.text)
    if not weights:
        return 11.0
    return weights.most_common(1)[0][0]


def _collect_page_range_text(
    pages: list[ExtractedPage],
    start_page: int,
    end_page: int,
) -> tuple[str, bool]:
    chunks: list[str] = []
    has_ocr = False
    for page in pages:
        if start_page <= page.page_num <= end_page:
            if page.ocr_applied or page.ocr_needed:
                has_ocr = True
            page_text = "\n\n".join(blk.text for blk in page.blocks if blk.text.strip())
            if page_text:
                chunks.append(page_text)
    return "\n\n".join(chunks), has_ocr


def _detect_via_outline(doc: ExtractedDocument) -> list[tuple[str, int]]:
    """Tier 1: Use embedded PDF Outline/TOC if it looks structurally valid."""
    if not doc.outline:
        return []

    # Prefer top-level entries (level 1); fall back to min level present
    min_level = min(e.level for e in doc.outline)
    top_entries = [e for e in doc.outline if e.level == min_level]
    if len(top_entries) < 2:
        top_entries = doc.outline

    # Deduplicate entries pointing to the exact same page (keep first)
    anchors: list[tuple[str, int]] = []
    seen_pages: set[int] = set()
    for entry in top_entries:
        if entry.page_num in seen_pages:
            continue
        seen_pages.add(entry.page_num)
        anchors.append((entry.title, entry.page_num))

    # Reject degenerate outlines (e.g. one bookmark per page for every page)
    if doc.page_count >= 10 and len(anchors) >= int(doc.page_count * 0.9):
        return []

    return sorted(anchors, key=lambda item: item[1])


def _detect_via_typography(doc: ExtractedDocument) -> list[tuple[str, int]]:
    """Tier 2: Detect chapter headings via font-size jumps and chapter regex patterns."""
    body_size = _compute_body_font_size(doc.pages)
    anchors: list[tuple[str, int]] = []
    seen_pages: set[int] = set()

    for page in doc.pages:
        if page.page_num in seen_pages:
            continue
        for blk in page.blocks[:4]:  # headings typically appear near top of page
            single_line = re.sub(r"\s+", " ", blk.text).strip()
            if not single_line or len(single_line) > 110:
                continue

            is_large_heading = blk.font_size >= body_size * 1.22 and blk.y_ratio_top <= 0.45
            matches_pattern = bool(CHAPTER_PATTERN_RE.match(single_line)) and (
                blk.font_size >= body_size * 1.05 or blk.is_bold
            )

            if is_large_heading or matches_pattern:
                anchors.append((single_line, page.page_num))
                seen_pages.add(page.page_num)
                break

    return anchors


def _split_chapterless_document(
    doc: ExtractedDocument,
    target_words: int = 2200,
) -> list[DetectedChapter]:
    """Fallback: Split chapterless documents into ~15-minute listening parts at paragraph boundaries."""
    full_text, has_ocr = _collect_page_range_text(doc.pages, 1, doc.page_count)
    paragraphs = [p.strip() for p in full_text.split("\n\n") if p.strip()]
    if not paragraphs:
        return [
            DetectedChapter(
                order_index=0,
                title=doc.title,
                section_type=SectionType.BODY_CHAPTER,
                is_enabled=True,
                start_page=1,
                end_page=max(1, doc.page_count),
                raw_text="",
                has_ocr_pages=has_ocr,
            )
        ]

    parts: list[list[str]] = []
    current: list[str] = []
    word_count = 0

    for para in paragraphs:
        p_words = len(para.split())
        if current and (word_count + p_words) > target_words:
            parts.append(current)
            current = [para]
            word_count = p_words
        else:
            current.append(para)
            word_count += p_words
    if current:
        parts.append(current)

    chapters: list[DetectedChapter] = []
    total_parts = len(parts)
    for idx, part_paras in enumerate(parts):
        title = doc.title if total_parts == 1 else f"Part {idx + 1}"
        chapters.append(
            DetectedChapter(
                order_index=idx,
                title=title,
                section_type=SectionType.BODY_CHAPTER,
                is_enabled=True,
                start_page=1,
                end_page=max(1, doc.page_count),
                raw_text="\n\n".join(part_paras),
                has_ocr_pages=has_ocr,
            )
        )
    return chapters


def detect_chapters(
    doc: ExtractedDocument,
    llm_provider: LLMProvider | None = None,
    target_fallback_words: int = 2200,
) -> list[DetectedChapter]:
    """Run Cascading Multi-Signal Chapter Detection across an extracted PDF."""
    anchors = _detect_via_outline(doc)
    if len(anchors) < 2:
        typo_anchors = _detect_via_typography(doc)
        if len(typo_anchors) >= 2:
            anchors = typo_anchors

    if not anchors:
        return _split_chapterless_document(doc, target_words=target_fallback_words)

    # If the first detected chapter starts after page 1, capture leading pages as Front Matter
    if anchors[0][1] > 1:
        anchors = [("Front Matter", 1), *anchors]

    titles = [title for title, _ in anchors]
    classifications = _classify_headings_with_llm(titles, llm_provider)

    chapters: list[DetectedChapter] = []
    for idx, ((title, start_page), section_type) in enumerate(zip(anchors, classifications)):
        if idx + 1 < len(anchors):
            end_page = max(start_page, anchors[idx + 1][1] - 1)
        else:
            end_page = max(start_page, doc.page_count)

        raw_text, has_ocr = _collect_page_range_text(doc.pages, start_page, end_page)
        chapters.append(
            DetectedChapter(
                order_index=idx,
                title=title,
                section_type=section_type,
                is_enabled=(section_type == SectionType.BODY_CHAPTER),
                start_page=start_page,
                end_page=end_page,
                raw_text=raw_text,
                has_ocr_pages=has_ocr,
            )
        )

    return chapters
