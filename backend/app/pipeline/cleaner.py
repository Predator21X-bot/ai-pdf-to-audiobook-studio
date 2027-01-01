from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field

import httpx

from app.providers.llm.base import LLMProvider

LIGATURE_MAP = {
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
    "\ufb05": "ft",
    "\ufb06": "st",
    "\u00ad": "",  # soft hyphen
    "\u200b": "",  # zero-width space
    "\ufeff": "",  # BOM
}

CITATION_RE = re.compile(r"\s*\[\d+(?:\s*[-,–]\s*\d+)*\]")
URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
WORD_RE = re.compile(r"[a-zA-Z0-9']+")
HYPHEN_LINEBREAK_RE = re.compile(r"([A-Za-z]{2,})-\n([a-z]{2,})")

REPAIR_SYSTEM_PROMPT = """You are a strict audiobook text restoration editor.
Your ONLY job is to repair PDF text-extraction glitches (broken words, merged words, stray OCR characters, broken punctuation) so the text reads naturally aloud.

STRICT RULES:
1. NEVER summarize, paraphrase, rewrite style, or omit any sentence or idea.
2. Preserve the author's exact wording and meaning.
3. Return ONLY the repaired text with no commentary, markdown fences, or preamble."""


@dataclass
class CleaningOptions:
    strip_citations: bool = True
    strip_urls: bool = True
    enable_ai_repair: bool = True
    anomaly_threshold: float = 0.35
    min_length_ratio: float = 0.80
    max_length_ratio: float = 1.25
    min_token_retention: float = 0.82
    min_sequence_similarity: float = 0.80


@dataclass
class FidelityResult:
    passed: bool
    length_ratio: float
    token_retention: float
    sequence_similarity: float
    reason: str | None = None


@dataclass
class CleaningReport:
    total_paragraphs: int = 0
    anomalous_paragraphs: int = 0
    llm_repaired_paragraphs: int = 0
    fidelity_reverts: int = 0
    llm_skipped_offline: int = 0
    revert_reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "total_paragraphs": self.total_paragraphs,
            "anomalous_paragraphs": self.anomalous_paragraphs,
            "llm_repaired_paragraphs": self.llm_repaired_paragraphs,
            "fidelity_reverts": self.fidelity_reverts,
            "llm_skipped_offline": self.llm_skipped_offline,
            "revert_reasons": self.revert_reasons[:20],
        }


def deterministic_clean(text: str, options: CleaningOptions | None = None) -> str:
    """Pass 1: Instant, 100%-verbatim deterministic normalization of PDF artifacts."""
    opts = options or CleaningOptions()
    if not text:
        return ""

    # 1. Expand ligatures and remove invisible characters
    for src, dst in LIGATURE_MAP.items():
        text = text.replace(src, dst)

    # Normalize line endings
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    # 2. Repair hyphenated words split across line breaks (e.g. "communi-\ncation")
    text = HYPHEN_LINEBREAK_RE.sub(r"\1\2", text)

    # 3. Preserve paragraph breaks while unwrapping mid-sentence hard line breaks
    raw_paragraphs = re.split(r"\n{2,}", text)
    cleaned_paragraphs: list[str] = []
    for para in raw_paragraphs:
        lines = [line.strip() for line in para.split("\n") if line.strip()]
        if not lines:
            continue
        merged = " ".join(lines)
        merged = unicodedata.normalize("NFKC", merged)

        if opts.strip_citations:
            merged = CITATION_RE.sub("", merged)
        if opts.strip_urls:
            merged = URL_RE.sub("", merged)

        # Collapse repeated horizontal whitespace & fix spacing before punctuation
        merged = re.sub(r"[ \t]{2,}", " ", merged)
        merged = re.sub(r"\s+([,.;:?!])", r"\1", merged)
        merged = merged.strip()
        if merged:
            cleaned_paragraphs.append(merged)

    return "\n\n".join(cleaned_paragraphs)


def score_paragraph_anomaly(paragraph: str, from_ocr: bool = False) -> float:
    """Pass 2A: Score a paragraph [0.0, 1.0] for PDF/OCR extraction anomalies."""
    if not paragraph.strip():
        return 0.0

    score = 0.0
    if from_ocr:
        score += 0.55

    length = len(paragraph)
    # 1. Unusual symbol / non-prose character density
    weird_chars = sum(
        1
        for ch in paragraph
        if ch in {"|", "~", "^", "\\", "\ufffd", "□", "■", "◊"}
    )
    if length > 0 and (weird_chars / length) > 0.01:
        score += 0.45

    # 2. Suspiciously long merged tokens (e.g. "thequickbrownfoxjumpedover")
    tokens = paragraph.split()
    if tokens:
        long_tokens = sum(1 for t in tokens if len(t) >= 24 and "-" not in t and "/" not in t)
        if long_tokens > 0:
            score += min(0.5, long_tokens * 0.25)

        # 3. Fragmented single-letter runs ("t h e  b o o k")
        single_alpha = sum(1 for t in tokens if len(t) == 1 and t.isalpha() and t.lower() not in {"a", "i"})
        if len(tokens) >= 6 and (single_alpha / len(tokens)) > 0.15:
            score += 0.45

    # 4. Internal camelCase glue typical of PDF space-loss ("wordNext" mid-sentence)
    glued_words = re.findall(r"\b[a-z]{3,}[A-Z][a-z]{2,}\b", paragraph)
    if len(glued_words) >= 2:
        score += 0.4

    return min(1.0, round(score, 3))


def verify_fidelity(
    original: str,
    repaired: str,
    options: CleaningOptions | None = None,
) -> FidelityResult:
    """Pass 3: Automated Fidelity Guardrail preventing LLM paraphrasing, omission, or hallucination."""
    opts = options or CleaningOptions()
    orig = original.strip()
    rep = repaired.strip()

    if not orig:
        return FidelityResult(True, 1.0, 1.0, 1.0)
    if not rep:
        return FidelityResult(False, 0.0, 0.0, 0.0, "empty_llm_output")

    length_ratio = len(rep) / len(orig)
    if not (opts.min_length_ratio <= length_ratio <= opts.max_length_ratio):
        return FidelityResult(
            False,
            round(length_ratio, 3),
            0.0,
            0.0,
            f"length_ratio_out_of_bounds({length_ratio:.2f})",
        )

    orig_words = [w.lower() for w in WORD_RE.findall(orig)]
    rep_words = [w.lower() for w in WORD_RE.findall(rep)]

    if orig_words:
        rep_word_set = set(rep_words)
        retained = sum(1 for w in orig_words if w in rep_word_set)
        token_retention = retained / len(orig_words)
    else:
        token_retention = 1.0

    seq_sim = difflib.SequenceMatcher(None, orig.lower(), rep.lower()).ratio()

    if token_retention < opts.min_token_retention and seq_sim < opts.min_sequence_similarity:
        return FidelityResult(
            False,
            round(length_ratio, 3),
            round(token_retention, 3),
            round(seq_sim, 3),
            f"fidelity_drift(retention={token_retention:.2f},sim={seq_sim:.2f})",
        )

    if seq_sim < opts.min_sequence_similarity:
        return FidelityResult(
            False,
            round(length_ratio, 3),
            round(token_retention, 3),
            round(seq_sim, 3),
            f"low_sequence_similarity({seq_sim:.2f})",
        )

    return FidelityResult(
        True,
        round(length_ratio, 3),
        round(token_retention, 3),
        round(seq_sim, 3),
    )


def clean_chapter_text(
    raw_text: str,
    llm_provider: LLMProvider | None = None,
    options: CleaningOptions | None = None,
    from_ocr: bool = False,
) -> tuple[str, CleaningReport]:
    """Run the complete 3-Pass Cleaning Pipeline on a chapter's raw text."""
    opts = options or CleaningOptions()
    pass1_text = deterministic_clean(raw_text, opts)
    paragraphs = [p for p in pass1_text.split("\n\n") if p.strip()]

    report = CleaningReport(total_paragraphs=len(paragraphs))
    final_paragraphs: list[str] = []

    for para in paragraphs:
        anomaly = score_paragraph_anomaly(para, from_ocr=from_ocr)
        if anomaly < opts.anomaly_threshold:
            final_paragraphs.append(para)
            continue

        report.anomalous_paragraphs += 1
        if not opts.enable_ai_repair or llm_provider is None:
            final_paragraphs.append(para)
            continue

        try:
            response = llm_provider.complete(
                system_prompt=REPAIR_SYSTEM_PROMPT,
                user_prompt=para,
                temperature=0.0,
            )
            candidate = response.text.strip()
        except (httpx.HTTPError, OSError, RuntimeError, ValueError):
            report.llm_skipped_offline += 1
            final_paragraphs.append(para)
            continue

        fidelity = verify_fidelity(para, candidate, opts)
        if fidelity.passed:
            report.llm_repaired_paragraphs += 1
            final_paragraphs.append(candidate)
        else:
            report.fidelity_reverts += 1
            if fidelity.reason:
                report.revert_reasons.append(fidelity.reason)
            final_paragraphs.append(para)

    return "\n\n".join(final_paragraphs), report
