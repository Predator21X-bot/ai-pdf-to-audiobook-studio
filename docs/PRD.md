# Product Requirements Document (PRD) — AI PDF-to-Audiobook Studio

> **Status:** Finalized v1 Blueprint
> **Last Updated:** 2026-12-22

---

## 1. Product Vision & Positioning

A self-hosted, personal studio application that converts PDFs into natural-sounding, well-structured audiobooks. Users upload PDFs from their personal library; the system extracts and cleans text while preserving original meaning, detects chapters, generates natural speech, and exports production-grade audiobooks.

## 2. Target User & Deployment Model

- **Target User:** Individual power users or small private groups managing a personal PDF/ebook library.
- **Deployment Model:** Self-hosted (e.g., Docker Compose on a personal server, NAS, or local workstation). No multi-tenant billing or public SaaS overhead in v1.
- **Primary Input (v1):** **Digital-native PDFs** (PDFs containing an embedded text layer, such as ebooks, non-fiction books, reports, and digital articles).
- **Future Input (v2+):** Scanned/image-based PDFs via OCR (the ingestion pipeline will include a clean extension seam for OCR fallback).

## 3. Core User Workflow

**Full Studio + Built-in Web Player** (Two-Stage Pipeline + Playback & Export):

1. **Upload & Ingest:** User uploads a digital-native PDF (plus optional cover/metadata override).
2. **Stage 1 — Prepare & Clean (Automated):** System extracts layout-aware text, runs AI cleaning with meaning-preservation guardrails, and detects chapter structure.
3. **Studio Review (Human-in-the-Loop):**
   - Inspect chapter list: toggle chapters on/off (e.g., skip TOC, copyright, index, references), rename, merge, or split chapters.
   - Inspect cleaned text side-by-side (diff view) against raw extracted text and make spot edits.
   - Select voice / speed / synthesis settings and play a short sample preview before committing to full synthesis.
   - *(Optional)* "Auto-Proceed" mode for trusted PDFs to skip manual review.
4. **Stage 2 — Synthesize & Master (Background Job):** System generates chapter audio with progress tracking, resumability, and loudness normalization.
5. **Listen & Export:**
   - **Built-in Web Player:** Stream audiobooks in-browser with chapter navigation, playback speed control, and saved resume position.
   - **Export:** Download packaged audiobooks for external players (e.g., Apple Books, Audiobookshelf, Plex).

## 4. Pipeline Capabilities (To Be Defined)

1. **PDF Ingestion & Layout Extraction:** Fast geometric extraction via `PyMuPDF` preserving bounding boxes, font hierarchy, reading order, and embedded outlines; deterministic stripping of repeating headers, footers, and page numbers.
2. **OCR Fallback Strategy:** Page-level Text Quality Gate detects scanned/image-only or garbled pages and routes only those pages to a pluggable local `OCRProvider` (e.g., Tesseract / RapidOCR) while flagging them in the Studio UI.
3. **AI Text Cleaning & Fidelity Guardrails:** Three-pass cleaner—deterministic normalization first, selective local LLM repair on anomalous chunks only, and an automated Fidelity Verifier that rejects paraphrasing/omissions and surfaces diffs in the Studio UI.
4. **Chapter Detection & Structure:** Cascading detector (PDF Outline → Typography/Regex clustering → lightweight LLM heading classification) that auto-tags and unchecks front/back matter, with ~15-minute auto-splitting for chapterless PDFs.
5. **Text-to-Speech (TTS) & Voice Engine:** Pluggable `TTSProvider` defaulting to local **Kokoro-82M (`kokoro-onnx`)** for natural, fast, \$0 narration; single narrator voice per book in v1 with sentence-aware chunking, speed control, and natural pause padding.
6. **Audio Assembly, Mastering & Export:** Per-chapter `FFmpeg` EBU R128 loudness normalization (`-18 LUFS`) for progressive Web Player Range streaming, plus on-demand **`M4B`** (with chapter markers, cover art, metadata) and **`MP3 ZIP`** exports.
7. **Storage, Job Orchestration & Resilience:** Docker Compose architecture with PostgreSQL, Redis + dedicated async worker, SSE real-time progress updates, chapter-level resumability, and a pluggable `StorageBackend` defaulting to local filesystem.

## 5. Non-Functional Requirements

- **Zero-Cost Local Default:** Full end-to-end book conversion runs locally at \$0 recurring API cost using local Ollama + Kokoro-82M.
- **Strict Text Fidelity:** AI text cleaning must never silently paraphrase, omit, or hallucinate content; deterministic cleaning runs first and automated Fidelity Guardrails verify every LLM edit.
- **Resumability & Fault Tolerance:** Long synthesis jobs survive worker restarts via chapter/chunk checkpointing; single-chapter edits only re-synthesize the affected chapter.
- **Progressive UX:** Users can listen to completed chapters in the built-in Web Player while remaining chapters continue synthesizing in the background.
- **Portability & Extensibility:** All external dependencies (`PDFExtractor`, `OCRProvider`, `LLMProvider`, `TTSProvider`, `StorageBackend`) sit behind clean interfaces for effortless cloud/GPU scale-up.
- **Self-Hosted Ergonomics:** One-command startup via `docker compose up` (connecting to host Ollama on macOS or containerized Ollama on Linux).

## 6. v1 vs. Future (v2+) Scope Boundary

| Capability | v1 (MVP Studio) | v2+ (Future Extensions) |
| :--- | :--- | :--- |
| **Input PDFs** | Digital-native PDFs + Page Quality Gate OCR fallback | Deep ML layout mode (`Docling`/`Marker`) for heavy scanned/academic PDFs |
| **AI & TTS Providers** | Local Ollama + Local Kokoro-82M (behind pluggable interfaces) | Cloud BYOK plugins (OpenAI, Gemini, ElevenLabs) + Voice-cloning GPU TTS (Chatterbox/F5-TTS) |
| **Narration** | Single narrator voice per book, speed & pause controls | Multi-character dialogue attribution & multi-voice casting |
| **Playback & Export** | Built-in Web Player (chapter nav, speed, resume) + `M4B` & `MP3 ZIP` | OPDS / Audiobookshelf auto-sync, mobile PWA offline caching |
| **Storage** | Local filesystem behind `StorageBackend` | S3 / MinIO / Cloudflare R2 backend |
| **Auth / Multi-User** | Single-user self-hosted (no auth overhead) | Optional multi-user auth, quotas, and library sharing |
