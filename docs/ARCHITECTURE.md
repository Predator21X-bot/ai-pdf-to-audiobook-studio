# System Architecture — AI PDF-to-Audiobook Studio

> **Status:** Finalized v1 Blueprint
> **Last Updated:** 2026-12-22

---

## 1. High-Level Architectural Goals

- **Self-Hosted & Local-First:** Runs locally at \$0 recurring API cost using local LLM and local TTS providers by default.
- **Pluggable & Scalable:** Clean provider interfaces (`OCRProvider`, `LLMProvider`, `TTSProvider`, `StorageBackend`) allow scaling from a single laptop/Docker host to cloud APIs and distributed workers without rewriting core pipeline logic.
- **Resumable Two-Stage Pipeline:** Decouples Stage 1 (*Ingest, Clean & Structure*) from Stage 2 (*Synthesize, Master & Package*), with persistent checkpoints and human-in-the-loop review in between.
- **Production-Quality Engineering:** Deterministic stages where possible, strict guardrails around AI transformations, structured observability, and clean separation of concerns.

## 2. High-Level Pipeline Overview

```mermaid
flowchart LR
    A[PDF Upload] --> B[1. PDF Ingestion & Layout Analysis]
    B --> C{Page Text Quality Gate}
    C -->|Digital Text OK| D[2. Deterministic Pre-Cleaning]
    C -->|Image / Garbled| C1[Pluggable OCRProvider]
    C1 --> D
    D --> E[3. Chapter Detection & Structuring]
    E --> F[4. AI Text Cleaning + Fidelity Guardrails]
    F --> G[Studio Review UI - HITL]
    G --> H[5. Chunked TTS Synthesis]
    H --> I[6. Audio Mastering & Assembly]
    I --> J[Web Player Streaming]
    I --> K[Audiobook Export - M4B/MP3]
```

## 3. Core Abstractions (Confirmed So Far)

| Abstraction | v1 Default (Local, \$0) | Future / Cloud Plugins |
| :--- | :--- | :--- |
| `LLMProvider` | Local Ollama (OpenAI-compatible API) | OpenAI, Gemini, Anthropic |
| `TTSProvider` | Local Kokoro-82M (`kokoro-onnx`) | Piper, Chatterbox, OpenAI TTS, ElevenLabs |
| `OCRProvider` | Local Tesseract / RapidOCR (fallback only via Quality Gate) | PaddleOCR, Apple Vision, Cloud Vision |
| `StorageBackend` | Local Filesystem (Docker volume `/data/books/...`) | S3, MinIO, Cloudflare R2 |

## 4. Pipeline Stage Specifications

### Stage 1: PDF Ingestion, Layout Extraction & OCR Seam
- **Extractor:** `PyMuPDF` (`fitz`) behind a `PDFExtractor` interface.
- **Extracted Intermediate Representation (IR):** Page-ordered structured blocks containing `{ text, bbox, font_size, font_flags, block_type, page_num }` plus PDF document metadata and embedded TOC/Outline tree.
- **Deterministic Noise Removal:** Cross-page geometric analysis identifies and strips repeating running headers, footers, and page numbers based on top/bottom margin zones and repetition frequency.
- **Page Text Quality Gate:** Evaluates each page for minimum character count and garbled/non-printable ratio (e.g., broken CID font encodings). Pages failing the gate are routed to `OCRProvider` (optional local fallback) and tagged in the Studio UI so the user knows which pages were OCR'd.

### Stage 2: Deterministic Pre-Cleaning, Selective AI Repair & Fidelity Guardrail
- **Pass 1 — Deterministic Normalizer:**
  - Unicode & ligature normalization (`ﬁ` → `fi`, smart quotes, zero-width spaces).
  - Cross-line and cross-page hyphenation repair (`communi-\ncation` → `communication` with dictionary/heuristic check for true compound words).
  - Mid-sentence hard line-wrap merging while preserving paragraph boundaries.
  - Configurable noise rules (inline citation brackets `[1]`, raw URLs, footnote markers).
- **Pass 2 — Anomaly Router & Selective `LLMProvider` Repair:**
  - Paragraph-level anomaly scorer detects OCR-sourced text, broken/merged tokens, abnormal punctuation/symbol density, or TTS-unfriendly abbreviations/formatting.
  - Only flagged chunks (~300–500 words) are sent to `LLMProvider` (default: local Ollama) with a strict minimal-edit system prompt.
- **Pass 3 — Automated Fidelity Guardrail:**
  - Computes token overlap, length ratio, and normalized edit distance between input and LLM output.
  - If drift exceeds strict bounds (e.g., model summarized, omitted, or paraphrased content), the chunk is auto-reverted to Pass 1 output and flagged for human inspection in the Studio diff UI.
  - Original raw text and cleaned text are both persisted to power the Studio side-by-side diff view.

### Stage 3: Chapter Detection & Document Structuring
- **Tier 1 — Embedded PDF Outline:** Extracts bookmark tree from `PyMuPDF` and validates page bounds/anchors against extracted text.
- **Tier 2 — Typography & Pattern Clustering:** Computes document body font size via statistical mode of text blocks; identifies heading candidates via font-size/weight ratios, vertical whitespace, and regex patterns (`Chapter`, `Part`, `Prologue`, numbered sections).
- **Tier 3 — Lightweight LLM Classification:** Sends only the compact candidate heading list (`[{ title, page, font_size, snippet }]`, ~1–2 KB) to `LLMProvider` to label each node as `BODY_CHAPTER`, `FRONT_MATTER`, or `BACK_MATTER`.
- **Chapterless Fallback:** Documents without detectable chapters are automatically segmented into ~15-minute (~2,200-word) listening parts at paragraph boundaries.
- **Studio Controls:** Users can toggle chapters on/off (front/back matter unchecked by default), rename, reorder, merge, or split chapters before Stage 2 synthesis.

### Stage 4: Sentence-Aware Chunking & TTS Synthesis
- **Provider Interface:** `TTSProvider.synthesize(text, voice_id, speed) -> AudioSegment` (default implementation: `KokoroONNXProvider`).
- **Sentence-Aware Chunker:** Splits chapter prose at clean sentence boundaries (~250–400 chars per chunk) to stay comfortably within Kokoro-82M's ~510 phoneme token limit without mid-sentence prosody breaks.
- **Narration Controls (v1):** Single narrator voice per book, configurable speaking rate (e.g., `0.8x–1.5x`), optional chapter title announcement, and configurable silence padding (e.g., `300ms` sentence, `700ms` paragraph, `1500ms` chapter header).
- **Resumability & Preview:** Synthesizes chapter-by-chapter (with chunk-level checkpointing) so long books survive crashes/restarts, and powers instant 10-second previews in the Studio Review UI.

### Stage 5: Audio Mastering, Web Streaming & Audiobook Export
- **Per-Chapter Mastering (`FFmpeg`):**
  - Stitches synthesized sentence chunks with configured silence padding.
  - Applies EBU R128 loudness normalization (`-18 LUFS`, `-1.5 dBTP` true peak) for consistent, ACX-friendly listening volume across all chapters.
  - Encodes per-chapter streamable audio (e.g., AAC/M4A or MP3) and records exact chapter duration in milliseconds.
- **Progressive Web Player Streaming:** Serves mastered chapter files via HTTP Range requests (`206 Partial Content`), enabling instant seeking and progressive playback (listening to Chapter 1 while later chapters synthesize).
- **On-Demand Packaging & Export:**
  - **`M4B` Export:** Concatenates mastered chapters via `FFmpeg`, injects `ffmetadata` chapter markers (computed from exact chapter durations), embeds cover art (auto-rendered from PDF Page 1 or user-uploaded), and writes MP4 tags (Title, Author, Narrator, Year).
  - **`MP3 ZIP` Export:** Packages cleanly numbered, ID3v2-tagged chapter MP3s (`01 - Chapter Title.mp3`) into a downloadable ZIP archive.
  - Exports are cached and invalidated automatically if any chapter audio or metadata changes.

## 5. Infrastructure, Orchestration & Storage

- **Deployment:** Docker Compose (`web`, `api`, `worker`, `postgres`, `redis`), connecting to local Ollama (on host for macOS Metal GPU acceleration, or containerized on Linux).
- **Relational Store (`PostgreSQL`):** Persists books, processing jobs, chapters (raw text, cleaned text, anomaly/fidelity flags, order, enabled flag, audio path, duration), exports, and user playback state (current chapter, timestamp, playback speed).
- **Async Job Queue (`Redis` + Dedicated Worker):** Decouples Stage 1 (*Ingest → Clean → Detect Chapters*) and Stage 2 (*Synthesize → Master → Export*) from HTTP request lifecycles. Supports cancellation, retries, and chapter-level resumability.
- **Real-Time Progress (`SSE`):** Worker publishes structured progress events (`stage`, `chapter_index`, `percent`, `eta`) to Redis Pub/Sub; API streams them to the Studio UI via Server-Sent Events.
- **File Storage (`StorageBackend`):**
  ```text
  /data/books/{book_id}/
  ├── source.pdf
  ├── cover.jpg
  ├── chapters/
  │   ├── {chapter_id}.m4a
  │   └── ...
  └── exports/
      ├── {book_slug}.m4b
      └── {book_slug}_mp3.zip
  ```

## 6. Technology Stack

| Layer | Technology | Rationale |
| :--- | :--- | :--- |
| **Frontend** | React, TypeScript, Vite, Tailwind CSS, shadcn/ui | Fast, lightweight SPA ideal for interactive Studio diff review & persistent audio player |
| **Backend API** | Python 3.12+, FastAPI, Pydantic v2 | Native Python ML/PDF ecosystem, async HTTP + SSE streaming, automatic OpenAPI docs |
| **ORM & Migrations** | SQLAlchemy 2.0, Alembic, PostgreSQL | Production-grade relational persistence and schema versioning |
| **Background Workers** | Celery + Redis | Process-pool execution for CPU-bound PDF/ONNX/FFmpeg jobs; Redis Pub/Sub feeds SSE |
| **PDF & OCR** | PyMuPDF (`fitz`), RapidOCR / Tesseract (`OCRProvider`) | Fast geometric extraction with bounding boxes & font metadata; OCR fallback via Quality Gate |
| **Local LLM** | Ollama (OpenAI-compatible client via `LLMProvider`) | \$0 local inference; runs natively on macOS for Apple Silicon Metal GPU speed |
| **Local TTS** | Kokoro-82M (`kokoro-onnx` via `TTSProvider`) | Natural audiobook prosody, Apache 2.0, faster than real-time on CPU/Apple Silicon |
| **Audio Mastering** | FFmpeg (`loudnorm`, `ffmetadata`, AAC/MP3) | EBU R128 loudness normalization (`-18 LUFS`), chaptered `M4B` and tagged `MP3 ZIP` export |

## 7. Core Relational Data Model

```mermaid
erDiagram
    BOOK ||--o{ CHAPTER : contains
    BOOK ||--o{ JOB : tracks
    BOOK ||--o{ EXPORT : produces
    BOOK ||--o| PLAYBACK_STATE : tracks

    BOOK {
        uuid id PK
        string title
        string author
        string status "UPLOADED|PREPARING|REVIEW|SYNTHESIZING|READY|FAILED"
        string source_pdf_path
        string cover_image_path
        int page_count
        string voice_id
        float speech_rate
        jsonb settings
        timestamp created_at
    }

    CHAPTER {
        uuid id PK
        uuid book_id FK
        int order_index
        string title
        string section_type "BODY_CHAPTER|FRONT_MATTER|BACK_MATTER"
        boolean is_enabled
        int start_page
        int end_page
        text raw_text
        text cleaned_text
        jsonb cleaning_report "anomaly_count, llm_repaired, fidelity_reverts, ocr_pages"
        string audio_status "PENDING|SYNTHESIZING|READY|STALE|FAILED"
        string audio_path
        int duration_ms
    }

    JOB {
        uuid id PK
        uuid book_id FK
        string job_type "PREPARE|SYNTHESIZE_BOOK|SYNTHESIZE_CHAPTER|EXPORT"
        string status "QUEUED|RUNNING|COMPLETED|FAILED|CANCELLED"
        float progress_pct
        string current_stage
        text error_message
        timestamp started_at
        timestamp completed_at
    }

    EXPORT {
        uuid id PK
        uuid book_id FK
        string format "M4B|MP3_ZIP"
        string file_path
        bigint file_size_bytes
        boolean is_stale
        timestamp created_at
    }

    PLAYBACK_STATE {
        uuid book_id PK,FK
        uuid current_chapter_id FK
        int position_ms
        float playback_speed
        timestamp updated_at
    }
```

## 8. Key API & Streaming Contracts

- **Books & Ingestion:**
  - `POST /api/books` — Upload PDF, create Book record, enqueue Stage 1 (`PREPARE`) Celery job.
  - `GET /api/books` / `GET /api/books/{id}` / `PATCH /api/books/{id}` / `DELETE /api/books/{id}`
- **Studio Review & Chapter Management:**
  - `GET /api/books/{id}/chapters` — List chapters with section tags, cleaning reports, and audio status.
  - `PATCH /api/chapters/{id}` — Edit cleaned text, title, or `is_enabled` (marks existing audio `STALE`).
  - `POST /api/books/{id}/chapters/reorder` / `merge` / `split` — Structural edits.
  - `POST /api/chapters/{id}/ai-repair` — Optional manual AI repair trigger on a specific chapter.
  - `POST /api/tts/preview` — Synthesize a ~10-second sample snippet for chosen voice/speed.
- **Synthesis, Streaming & Export:**
  - `POST /api/books/{id}/synthesize` — Enqueue Stage 2 synthesis for enabled chapters (or single chapter).
  - `GET /api/jobs/{id}/events` — **Server-Sent Events (SSE)** stream of real-time progress.
  - `GET /api/chapters/{id}/audio` — HTTP Range (`206 Partial Content`) stream for Web Player.
  - `PUT /api/books/{id}/playback` — Persist playback position, current chapter, and speed.
  - `POST /api/books/{id}/exports` (`format: M4B | MP3_ZIP`) & `GET /api/exports/{id}/download`.

## 9. Proposed Monorepo Structure

```text
audiobook-studio/
├── docker-compose.yml
├── docs/
│   ├── PRD.md
│   ├── ARCHITECTURE.md
│   ├── DECISIONS.md
│   └── ROADMAP.md
├── backend/
│   ├── pyproject.toml
│   ├── alembic/
│   └── app/
│       ├── main.py              # FastAPI app & routers
│       ├── config.py            # Typed settings (provider selection, paths)
│       ├── db/                  # SQLAlchemy models & session
│       ├── api/                 # REST + SSE endpoints
│       ├── workers/             # Celery app & task definitions
│       ├── providers/           # Pluggable interfaces & implementations
│       │   ├── llm/             # base.py, ollama.py, (future: openai.py)
│       │   ├── tts/             # base.py, kokoro.py, (future: piper.py)
│       │   ├── ocr/             # base.py, rapidocr.py
│       │   └── storage/         # base.py, local.py, (future: s3.py)
│       └── pipeline/            # Core domain logic
│           ├── extractor.py     # PyMuPDF + Quality Gate + Header/Footer strip
│           ├── cleaner.py       # Pass 1 Deterministic + Pass 2 Anomaly + Pass 3 Fidelity
│           ├── chapters.py      # Cascading Outline + Typography + LLM Classifier
│           ├── chunker.py       # Sentence-aware TTS chunker
│           └── audio.py         # FFmpeg mastering, M4B & MP3 ZIP export
└── frontend/
    ├── package.json
    └── src/
        ├── pages/               # Library, Studio Review, Player
        ├── components/          # ChapterTree, DiffEditor, VoicePreview, AudioPlayer
        └── lib/                 # Typed API client & SSE hook
```
