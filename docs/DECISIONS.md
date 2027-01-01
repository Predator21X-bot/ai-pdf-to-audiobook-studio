# Architecture Decision Records (ADRs)

This log captures every product and technical decision made during the design phase, along with the options considered and rationale.

---

## ADR-001: Product Shape & Initial PDF Scope

- **Date:** 2026-12-22
- **Status:** Accepted
- **Decision:** Build as a **Self-Hosted / Personal Studio Tool** optimized for **digital-native PDFs** in v1.
- **Alternatives Considered:**
  1. Multi-tenant Consumer Web SaaS (rejected: adds auth, billing, quotas, and multi-tenant isolation overhead before core pipeline quality is proven).
  2. Academic / Technical Paper Reader (deferred: extreme math/table/citation complexity narrows early focus, though digital-native layout extraction will still handle common structured PDFs cleanly).
  3. Scanned + Digital PDFs from day one (deferred: OCR adds heavy compute/GPU and accuracy complexity; we will design a clean OCR seam/fallback for v2).
- **Consequences:**
  - Single-user / private deployment model (Docker-friendly, local/self-hosted storage).
  - Can optimize v1 PDF extraction around structured text, layout geometry, and PDF outlines/bookmarks rather than heavy OCR first.
  - Still need to handle "hybrid" PDFs gracefully (e.g., detect image-only pages and warn or route to an optional OCR plugin later).

---

## ADR-002: Core User Workflow — Full Studio + Built-in Web Player

- **Date:** 2026-12-22
- **Status:** Accepted
- **Decision:** Adopt a **Two-Stage Studio ("Prepare & Review" → "Synthesize")** paired with a **Built-in Web Player** and external audiobook export.
- **Alternatives Considered:**
  1. Fire-and-Forget Batch Pipeline (rejected: high risk of wasting TTS compute/credits on bad chapter boundaries, front/back matter, or extraction artifacts).
  2. Two-Stage Studio without Web Player (rejected: having an integrated player makes the self-hosted studio a complete personal audiobook hub while still supporting external export).
- **Consequences:**
  - Pipeline must be cleanly decoupled into two resumable stages persisted in a database (Raw/Cleaned Document + Chapter Tree → Audio Synthesis + Packaging).
  - UI requires a lightweight chapter/diff review workspace and an HTML5 audio player supporting HTTP Range streaming, chapter markers, and playback state persistence.
  - Per-chapter audio generation enables both fast sample previews and chapter-level re-synthesis when the user edits a single chapter.

---

## ADR-003: AI & TTS Execution Strategy — Hybrid Pluggable with 100% Local Default

- **Date:** 2026-12-22
- **Status:** Accepted
- **Decision:** Build a **pluggable provider abstraction layer** (`LLMProvider`, `TTSProvider`) that defaults to **100% local, zero-cost execution** for v1, while allowing Cloud APIs (OpenAI, Gemini, ElevenLabs) to be swapped in via configuration/BYOK in the future.
- **Context:** Personal use + portfolio/resume project with a \$0 recurring API budget today, while demonstrating production-ready extensibility and scalability.
- **Alternatives Considered:**
  1. Hardcoded local-only stack (rejected: limits future scalability and weakens architectural extensibility).
  2. Cloud-API-first (rejected: unacceptable per-book cost for personal use without an API budget).
- **Consequences:**
  - All LLM calls go through an OpenAI-compatible / abstract `LLMProvider` interface (defaulting to local **Ollama** or equivalent local inference server).
  - All TTS calls go through an abstract `TTSProvider` interface (defaulting to lightweight, high-naturalness local TTS such as **Kokoro-82M** that runs smoothly on CPU/Apple Silicon without requiring an enterprise GPU).
  - Prompt design and chunking must be engineered to work reliably with smaller local models (e.g., 7B–14B parameter models) rather than assuming frontier-model context windows.

---

## ADR-004: PDF Ingestion, Layout Extraction & OCR Fallback

- **Date:** 2026-12-22
- **Status:** Accepted
- **Decision:** Use **PyMuPDF (`fitz`)** for fast, layout-aware geometric extraction paired with deterministic header/footer stripping, a **Page Text Quality Gate**, and a pluggable local **`OCRProvider`** fallback (e.g., Tesseract / RapidOCR) for image-only or garbled pages.
- **Alternatives Considered:**
  1. ML Document-Layout Engine (`Docling` / `Marker`) as default (rejected for v1: heavy RAM/GPU footprint and slower per-page processing on local machines without dedicated GPUs).
  2. Tiered PyMuPDF + Docling dual-engine in v1 (deferred: keep v1 focused on one rock-solid extractor behind a clean `PDFExtractor` interface so Docling can be added as a plugin later).
- **Consequences:**
  - Blazing-fast extraction (~1–3s for a 300-page digital PDF on CPU) preserving bounding boxes, font sizes, font weights, and PDF outline metadata.
  - Repeating headers, footers, and page numbers are stripped deterministically via bounding-box Y-position and cross-page frequency heuristics before any LLM sees the text.
  - Every page passes through a Quality Gate (character density + garbled/CID symbol ratio); failing pages are routed to the pluggable `OCRProvider` (or flagged in the Studio UI if OCR is disabled).

---

## ADR-005: AI Text Cleaning — Deterministic-First + Selective AI Repair + Fidelity Guardrail

- **Date:** 2026-12-22
- **Status:** Accepted
- **Decision:** Implement a 3-pass cleaning pipeline: **Pass 1 (Deterministic Normalization)** → **Pass 2 (Anomaly Router + Selective Local LLM Repair)** → **Pass 3 (Automated Fidelity Guardrail)**, with manual per-chapter AI repair available on demand in the Studio UI.
- **Alternatives Considered:**
  1. Full-book chunked LLM rewriting (rejected: too slow on local 7B–14B models for 300+ page books and unnecessarily increases risk of subtle paraphrasing on already-clean prose).
  2. Deterministic-only with manual AI trigger (rejected: misses automated recovery of tricky extraction/OCR/abbreviation issues out of the box).
- **Consequences:**
  - ~80% of PDF artifacts (ligatures, cross-line hyphenation, hard wraps, whitespace, configurable citation/URL stripping) are solved instantaneously with 100% verbatim fidelity.
  - Only paragraphs scoring above an anomaly threshold (broken/merged words, OCR-flagged pages, dense symbols/abbreviations, fragmented sentences) are routed to `LLMProvider` in small ~300–500 word chunks.
  - Every LLM output is checked by a deterministic **Fidelity Verifier** (length ratio, token retention / similarity bounds, sentence count sanity). If the LLM hallucinates, summarizes, or drifts beyond threshold, the system auto-reverts that chunk to Pass 1 and flags it in the Studio diff view.

---

## ADR-006: Chapter Detection — Cascading Multi-Signal + Lightweight LLM Classification

- **Date:** 2026-12-22
- **Status:** Accepted
- **Decision:** Implement a 3-tier cascading chapter detector: **1) Validated Embedded PDF Outline** → **2) Typography & Regex Clustering** (body font-size histogram + heading jumps) → **3) Lightweight LLM Classification** on the candidate heading list only (~1–2 KB) to classify `BODY_CHAPTER`, `FRONT_MATTER`, and `BACK_MATTER`, plus a ~15-minute paragraph-boundary fallback for chapterless documents.
- **Alternatives Considered:**
  1. Strictly deterministic keyword lists only (rejected: misses varied front/back matter titles and ambiguous headings).
  2. Fixed-duration splitting only (rejected: loses real book structure and forces manual work in the Studio UI).
- **Consequences:**
  - Works reliably on both well-structured PDFs (with outlines) and flat PDFs (without outlines).
  - Sending only the heading list to the local LLM keeps classification latency ~1–2 seconds even on local hardware.
  - Non-body sections (`TOC`, `COPYRIGHT`, `INDEX`, `REFERENCES`) are automatically unchecked by default in the Studio Review UI, while remaining fully overridable (toggle, rename, merge, split).

---

## ADR-007: Text-to-Speech Engine & Narration Scope

- **Date:** 2026-12-22
- **Status:** Accepted
- **Decision:** Default to **Kokoro-82M (`kokoro-onnx`)** behind the pluggable `TTSProvider` interface, scoped to **single narrator voice per book** in v1.
- **Alternatives Considered:**
  1. Piper TTS (deferred as optional plugin: faster on ultra-low-end CPUs, but flatter prosody for long-form audiobooks).
  2. Chatterbox / F5-TTS / XTTS-v2 (deferred as optional GPU plugins: voice cloning is compelling, but GPU requirements, latency, and long-passage hallucination risk hurt v1 reliability on local laptops).
  3. Multi-character dialogue voices (deferred to v2: requires reliable LLM speaker attribution and significantly increases error surface).
- **Consequences:**
  - Runs faster than real-time on local CPU / Apple Silicon at \$0 cost with Apache 2.0 licensing and high naturalness.
  - Because Kokoro-82M has a per-call phoneme token limit (~510 phonemes), Stage 4 must include a **Sentence-Aware TTS Chunker** (~250–400 chars per segment) with configurable natural silence padding between sentences, paragraphs, and chapter titles.
  - Supports voice selection, speaking speed, and short Studio preview synthesis prior to full-book generation.

---

## ADR-008: Audio Mastering, Streaming & Audiobook Export

- **Date:** 2026-12-22
- **Status:** Accepted
- **Decision:** Master and store audio **per chapter** using `FFmpeg` (EBU R128 loudness normalization) for progressive Web Player streaming, and generate **`M4B`** (with embedded chapter markers, cover art, and metadata) and **`MP3 ZIP`** exports on demand.
- **Alternatives Considered:**
  1. Single monolithic M4B only (rejected: blocks listening until the entire book finishes and forces full remuxing after any single-chapter edit).
  2. Chapter MP3s only without M4B (rejected: misses native single-file chaptered audiobook support in Apple Books, Audiobookshelf, and Plex).
- **Consequences:**
  - Users can start listening to Chapter 1 in the built-in Web Player while later chapters are still synthesizing (HTTP `206 Partial Content` Range streaming).
  - Editing a chapter in the Studio only requires re-synthesizing and re-mastering that single chapter, invalidating cached exports cleanly.
  - Export pipeline uses `FFmpeg` + `ffmetadata` to assemble chapter-indexed `M4B` (AAC) with auto-extracted Page 1 cover art (or user override) and tagged `MP3 ZIP` archives.

---

## ADR-009: Infrastructure — PostgreSQL + Redis Worker + Pluggable Local Storage

- **Date:** 2026-12-22
- **Status:** Accepted
- **Decision:** Deploy via **Docker Compose** using **PostgreSQL** for relational state, **Redis + dedicated background worker** for async pipeline jobs with **SSE** real-time progress, and a pluggable **`StorageBackend`** defaulting to **Local Filesystem** (Docker volume).
- **Alternatives Considered:**
  1. Single-container SQLite + in-process worker (rejected: weaker concurrency and horizontal scaling story for long-running TTS workloads).
  2. Adding MinIO S3 locally from day one (deferred: extra container overhead when `StorageBackend` already provides clean S3/R2 portability).
- **Consequences:**
  - Clean separation between API server and compute-heavy pipeline workers (PDF extraction, LLM cleaning, Kokoro TTS, FFmpeg mastering).
  - Real-time job and chapter progress streams to the frontend via Redis Pub/Sub → Server-Sent Events (SSE).
  - Structured local storage layout (`/data/books/{book_id}/{source.pdf, cover.jpg, chapters/, exports/}`) can later be pointed at S3/MinIO/R2 by swapping `StorageBackend`.

---

## ADR-010: Technology Stack — FastAPI + Celery + React (Vite) + Ollama

- **Date:** 2026-12-22
- **Status:** Accepted
- **Decision:**
  - **Backend API:** Python 3.12+, **FastAPI**, Pydantic v2, **SQLAlchemy 2.0** + **Alembic**.
  - **Background Worker:** **Celery** + **Redis** (process pools for CPU-bound PyMuPDF, ONNX TTS, and FFmpeg tasks) + Redis Pub/Sub → **SSE** for real-time progress.
  - **Local AI Runtime:** **Ollama** (running natively on host macOS for Apple Silicon Metal acceleration, reachable from Docker via `host.docker.internal:11434`; containerized optional on Linux/CUDA).
  - **Frontend:** **React + TypeScript + Vite + Tailwind CSS + shadcn/ui**.
- **Alternatives Considered:**
  1. Next.js App Router (rejected: SSR adds unnecessary complexity for a self-hosted studio SPA with a persistent client-side audio player and diff workspace).
  2. ARQ async worker (rejected: Celery handles CPU-bound PDF/ONNX/FFmpeg workloads more cleanly via process pools and offers stronger industry/resume recognition).
- **Consequences:**
  - Entire ML/PDF/Audio pipeline runs natively in Python with zero cross-language IPC friction.
  - Frontend is fast to develop, snappy in-browser, and cleanly decoupled via a typed REST + SSE API contract.
