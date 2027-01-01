from __future__ import annotations

import re
from dataclasses import dataclass

# Common abbreviations whose trailing period should NOT trigger a sentence split
ABBREVIATIONS = {
    "mr.",
    "mrs.",
    "ms.",
    "dr.",
    "prof.",
    "sr.",
    "jr.",
    "st.",
    "vs.",
    "etc.",
    "e.g.",
    "i.e.",
    "fig.",
    "vol.",
    "no.",
    "ch.",
}

SENTENCE_BOUNDARY_RE = re.compile(r'(?<=[.!?])(?:["\')\]]+)?\s+')
CLAUSE_SPLIT_RE = re.compile(r"(?<=[;:,—–])\s+")


@dataclass(frozen=True)
class ChunkingConfig:
    max_chars: int = 360
    sentence_pause_ms: int = 300
    paragraph_pause_ms: int = 700
    chapter_title_pause_ms: int = 1400
    announce_chapter_title: bool = True


@dataclass(frozen=True)
class TTSChunk:
    index: int
    text: str
    pause_after_ms: int
    is_title: bool = False


def split_sentences(paragraph: str) -> list[str]:
    """Split a paragraph into natural sentences while protecting common abbreviations."""
    text = re.sub(r"\s+", " ", paragraph).strip()
    if not text:
        return []

    raw_parts = SENTENCE_BOUNDARY_RE.split(text)
    merged: list[str] = []

    for part in raw_parts:
        part = part.strip()
        if not part:
            continue
        if merged:
            prev_last_word = merged[-1].split()[-1].lower().strip("\"'()[]")
            if prev_last_word in ABBREVIATIONS:
                merged[-1] = f"{merged[-1]} {part}"
                continue
        merged.append(part)

    return merged


def _split_oversized_sentence(sentence: str, max_chars: int) -> list[str]:
    """Break an exceptionally long sentence at clause punctuation or word boundaries."""
    if len(sentence) <= max_chars:
        return [sentence]

    clauses = [c.strip() for c in CLAUSE_SPLIT_RE.split(sentence) if c.strip()]
    pieces: list[str] = []
    current = ""

    for clause in clauses:
        if len(clause) > max_chars:
            if current:
                pieces.append(current)
                current = ""
            # Word-level wrap fallback
            words = clause.split()
            buf = ""
            for word in words:
                candidate = f"{buf} {word}".strip() if buf else word
                if len(candidate) > max_chars and buf:
                    pieces.append(buf)
                    buf = word
                else:
                    buf = candidate
            if buf:
                pieces.append(buf)
            continue

        candidate = f"{current} {clause}".strip() if current else clause
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                pieces.append(current)
            current = clause

    if current:
        pieces.append(current)

    return pieces


def chunk_chapter_for_tts(
    chapter_title: str,
    cleaned_text: str,
    config: ChunkingConfig | None = None,
) -> list[TTSChunk]:
    """Chunk a cleaned chapter into sentence-aware TTS segments within Kokoro-82M token bounds."""
    cfg = config or ChunkingConfig()
    chunks: list[TTSChunk] = []

    if cfg.announce_chapter_title and chapter_title.strip():
        chunks.append(
            TTSChunk(
                index=len(chunks),
                text=chapter_title.strip(),
                pause_after_ms=cfg.chapter_title_pause_ms,
                is_title=True,
            )
        )

    paragraphs = [p.strip() for p in cleaned_text.split("\n\n") if p.strip()]
    for para in paragraphs:
        sentences = split_sentences(para)
        expanded: list[str] = []
        for sent in sentences:
            expanded.extend(_split_oversized_sentence(sent, cfg.max_chars))

        para_buffers: list[str] = []
        buf = ""
        for seg in expanded:
            candidate = f"{buf} {seg}".strip() if buf else seg
            if len(candidate) <= cfg.max_chars:
                buf = candidate
            else:
                if buf:
                    para_buffers.append(buf)
                buf = seg
        if buf:
            para_buffers.append(buf)

        for idx_in_para, text_chunk in enumerate(para_buffers):
            is_last_in_para = idx_in_para == len(para_buffers) - 1
            pause_ms = cfg.paragraph_pause_ms if is_last_in_para else cfg.sentence_pause_ms
            chunks.append(
                TTSChunk(
                    index=len(chunks),
                    text=text_chunk,
                    pause_after_ms=pause_ms,
                    is_title=False,
                )
            )

    return chunks
