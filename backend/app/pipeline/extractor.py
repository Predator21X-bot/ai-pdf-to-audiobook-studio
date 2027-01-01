from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import fitz  # PyMuPDF

from app.providers.ocr.base import OCRProvider

PAGE_NUMBER_RE = re.compile(
    r"^(?:page\s*)?\d{1,5}(?:\s*(?:of|/)\s*\d{1,5})?$|^[ivxlcdm]{1,7}$",
    re.IGNORECASE,
)


@dataclass
class TextBlock:
    page_num: int  # 1-indexed
    text: str
    bbox: tuple[float, float, float, float]
    font_size: float
    is_bold: bool
    y_ratio_top: float
    y_ratio_bottom: float


@dataclass
class ExtractedPage:
    page_num: int  # 1-indexed
    width: float
    height: float
    blocks: list[TextBlock] = field(default_factory=list)
    ocr_applied: bool = False
    ocr_needed: bool = False
    quality_issue: str | None = None


@dataclass
class OutlineEntry:
    level: int
    title: str
    page_num: int  # 1-indexed


@dataclass
class ExtractedDocument:
    title: str
    author: str | None
    page_count: int
    pages: list[ExtractedPage]
    outline: list[OutlineEntry]
    cover_image_bytes: bytes | None = None
    stripped_header_footer_blocks: int = 0
    ocr_pages: list[int] = field(default_factory=list)
    ocr_needed_pages: list[int] = field(default_factory=list)


def _normalize_margin_signature(text: str) -> str:
    """Normalize digits out of candidate headers/footers so 'Chapter 1  14' matches across pages."""
    collapsed = re.sub(r"\s+", " ", text.strip()).lower()
    return re.sub(r"\d+", "#", collapsed)


def _evaluate_page_quality(raw_text: str, has_images: bool) -> tuple[bool, str | None]:
    """Page Text Quality Gate: detects image-only pages or broken CID/garbled text layers."""
    stripped = raw_text.strip()
    if len(stripped) < 25:
        if has_images:
            return False, "image_only_or_low_text"
        return True, None  # genuinely blank/divider page

    total = len(stripped)
    garbled = sum(
        1
        for ch in stripped
        if ch == "\ufffd" or unicodedata.category(ch) in {"Co", "Cn"}
    )
    if total > 0 and (garbled / total) > 0.08:
        return False, f"garbled_encoding_ratio={garbled / total:.2f}"

    return True, None


def extract_pdf(
    pdf_path: Path,
    ocr_provider: OCRProvider | None = None,
    render_cover: bool = True,
    fallback_title: str | None = None,
) -> ExtractedDocument:
    """Extract layout-aware blocks, outline, cover art, and strip repeating headers/footers."""
    doc = fitz.open(pdf_path)
    try:
        metadata = doc.metadata or {}
        title = (metadata.get("title") or "").strip() or (fallback_title or "").strip() or pdf_path.stem
        author = (metadata.get("author") or "").strip() or None
        page_count = len(doc)

        raw_toc = doc.get_toc(simple=True) or []
        outline = [
            OutlineEntry(level=int(level), title=str(entry_title).strip(), page_num=int(page))
            for level, entry_title, page in raw_toc
            if str(entry_title).strip() and 1 <= int(page) <= page_count
        ]

        cover_bytes: bytes | None = None
        if render_cover and page_count > 0:
            pix = doc[0].get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
            cover_bytes = pix.tobytes("jpeg")

        pages: list[ExtractedPage] = []
        ocr_pages: list[int] = []
        ocr_needed_pages: list[int] = []

        for idx, page in enumerate(doc):
            page_num = idx + 1
            rect = page.rect
            width = float(rect.width) or 1.0
            height = float(rect.height) or 1.0

            raw_page_text = page.get_text("text") or ""
            has_images = len(page.get_images(full=False)) > 0
            quality_ok, issue = _evaluate_page_quality(raw_page_text, has_images)

            extracted_page = ExtractedPage(page_num=page_num, width=width, height=height)

            if not quality_ok:
                extracted_page.quality_issue = issue
                if ocr_provider is not None:
                    pix = page.get_pixmap(matrix=fitz.Matrix(2.0, 2.0), alpha=False)
                    ocr_text = ocr_provider.extract_text_from_image(pix.tobytes("png")).strip()
                    extracted_page.ocr_applied = True
                    ocr_pages.append(page_num)
                    if ocr_text:
                        extracted_page.blocks.append(
                            TextBlock(
                                page_num=page_num,
                                text=ocr_text,
                                bbox=(0.0, 0.0, width, height),
                                font_size=11.0,
                                is_bold=False,
                                y_ratio_top=0.1,
                                y_ratio_bottom=0.9,
                            )
                        )
                else:
                    extracted_page.ocr_needed = True
                    ocr_needed_pages.append(page_num)
                pages.append(extracted_page)
                continue

            page_dict = page.get_text("dict", sort=True)
            for block in page_dict.get("blocks", []):
                if block.get("type") != 0:  # text blocks only
                    continue

                lines_text: list[str] = []
                font_sizes: list[float] = []
                bold_chars = 0
                total_chars = 0

                for line in block.get("lines", []):
                    span_texts: list[str] = []
                    for span in line.get("spans", []):
                        stext = span.get("text", "")
                        if not stext:
                            continue
                        span_texts.append(stext)
                        char_count = len(stext.strip())
                        if char_count > 0:
                            font_sizes.extend([float(span.get("size", 11.0))] * char_count)
                            flags = int(span.get("flags", 0))
                            font_name = str(span.get("font", "")).lower()
                            if (flags & 16) or "bold" in font_name:
                                bold_chars += char_count
                            total_chars += char_count
                    joined_line = "".join(span_texts).rstrip()
                    if joined_line:
                        lines_text.append(joined_line)

                block_text = "\n".join(lines_text).strip()
                if not block_text:
                    continue

                x0, y0, x1, y1 = [float(v) for v in block.get("bbox", (0, 0, width, height))]
                median_size = sorted(font_sizes)[len(font_sizes) // 2] if font_sizes else 11.0
                is_bold = total_chars > 0 and (bold_chars / total_chars) >= 0.6

                extracted_page.blocks.append(
                    TextBlock(
                        page_num=page_num,
                        text=block_text,
                        bbox=(x0, y0, x1, y1),
                        font_size=round(median_size, 2),
                        is_bold=is_bold,
                        y_ratio_top=y0 / height,
                        y_ratio_bottom=y1 / height,
                    )
                )

            pages.append(extracted_page)

        stripped_count = _strip_repeating_headers_and_footers(pages)

        return ExtractedDocument(
            title=title,
            author=author,
            page_count=page_count,
            pages=pages,
            outline=outline,
            cover_image_bytes=cover_bytes,
            stripped_header_footer_blocks=stripped_count,
            ocr_pages=ocr_pages,
            ocr_needed_pages=ocr_needed_pages,
        )
    finally:
        doc.close()


def _strip_repeating_headers_and_footers(pages: list[ExtractedPage]) -> int:
    """Deterministically remove repeating top/bottom margin headers, footers, and page numbers."""
    if len(pages) < 2:
        return 0

    top_signatures: Counter[str] = Counter()
    bottom_signatures: Counter[str] = Counter()

    for page in pages:
        seen_top: set[str] = set()
        seen_bottom: set[str] = set()
        for blk in page.blocks:
            if len(blk.text) > 140:
                continue
            sig = _normalize_margin_signature(blk.text)
            if blk.y_ratio_bottom <= 0.12:
                seen_top.add(sig)
            elif blk.y_ratio_top >= 0.88:
                seen_bottom.add(sig)
        top_signatures.update(seen_top)
        bottom_signatures.update(seen_bottom)

    min_repeats = max(2, int(len(pages) * 0.25))
    repeating_top = {sig for sig, count in top_signatures.items() if count >= min_repeats}
    repeating_bottom = {sig for sig, count in bottom_signatures.items() if count >= min_repeats}

    stripped = 0
    for page in pages:
        kept: list[TextBlock] = []
        for blk in page.blocks:
            text_stripped = blk.text.strip()
            in_top = blk.y_ratio_bottom <= 0.12
            in_bottom = blk.y_ratio_top >= 0.88
            is_short = len(text_stripped) <= 140

            if is_short and (in_top or in_bottom):
                sig = _normalize_margin_signature(text_stripped)
                if PAGE_NUMBER_RE.match(text_stripped):
                    stripped += 1
                    continue
                if in_top and sig in repeating_top:
                    stripped += 1
                    continue
                if in_bottom and sig in repeating_bottom:
                    stripped += 1
                    continue

            kept.append(blk)
        page.blocks = kept

    return stripped
