# Implementation Roadmap — AI PDF-to-Audiobook Studio

> **Status:** All v1 Phases (0–5) Complete ✅
> **Last Updated:** 2026-12-22

This roadmap breaks the finalized architecture into vertical, testable milestones so each phase delivers verifiable progress.

---

## Phase 0: Project Skeleton & Local Infrastructure ✅
- [x] Initialize monorepo layout (`backend/`, `frontend/`, `docker-compose.yml`).
- [x] Set up PostgreSQL, Redis, FastAPI healthcheck/readiness, Celery worker ping, and Alembic initial migration (`0001_initial_schema`).
- [x] Wire pluggable provider interfaces (`LLMProvider`/Ollama, `TTSProvider`/Kokoro, `OCRProvider`, `StorageBackend`/Local FS) and readiness probes.
- [x] Scaffold Vite + React + TypeScript + Tailwind CSS frontend shell with live System Readiness dashboard.

## Phase 1: Stage 1 Pipeline — Ingestion, Cleaning & Chapter Detection ✅
- [x] Implement `PyMuPDF` geometric extractor ([extractor.py](../backend/app/pipeline/extractor.py)), cross-page header/footer stripper, and Page Text Quality Gate (+ `OCRProvider` seam).
- [x] Implement 3-Pass Text Cleaner ([cleaner.py](../backend/app/pipeline/cleaner.py)): Deterministic Normalizer, Paragraph Anomaly Scorer + selective `OllamaLLMProvider` repair, and Automated Fidelity Guardrail.
- [x] Implement Cascading Chapter Detector ([chapters.py](../backend/app/pipeline/chapters.py)): PDF Outline → Typography/Regex → lightweight LLM heading classifier + ~15-min fallback.
- [x] Wire up Stage 1 orchestrator ([prepare.py](../backend/app/pipeline/prepare.py)), Celery `prepare_book` task, Books/Chapters REST APIs, SSE `/api/jobs/{id}/events`, and stateless `/api/pipeline/analyze`.
- [x] Verify with unit & end-to-end PDF fixture tests (`9/9` passing).

## Phase 2: Studio Review UI (Human-in-the-Loop) ✅
- [x] Build PDF Upload Dropzone ([UploadDropzone.tsx](../frontend/src/components/UploadDropzone.tsx)) with Local Ollama AI Repair toggle and instant Stage 1 analysis.
- [x] Build Interactive Chapter Manager ([ChapterSidebar.tsx](../frontend/src/components/ChapterSidebar.tsx)) with cover thumbnail, front/back-matter badges, enable/disable toggles, reorder, merge, split, and OCR/Fidelity warnings.
- [x] Build Side-by-Side Raw vs. Cleaned Diff Viewer & Inline Editor ([DiffWorkspace.tsx](../frontend/src/components/DiffWorkspace.tsx), [diff.ts](../frontend/src/lib/diff.ts)) with Cleaning Report telemetry and Narrator Voice/Speed controls.
- [x] Add `/api/tts/voices`, `/api/books/{id}/chapters/reorder|merge`, and full-text `/api/pipeline/analyze` support.

## Phase 3: Stage 2 Pipeline — Kokoro TTS & FFmpeg Mastering ✅
- [x] Implement `KokoroONNXProvider` ([kokoro.py](../backend/app/providers/tts/kokoro.py)) + Sentence-Aware Chunker ([chunker.py](../backend/app/pipeline/chunker.py)) with abbreviation protection and pause hierarchy.
- [x] Implement PCM/WAV stitching, chunk-level checkpointing/resumability, and `FFmpeg` EBU R128 loudness normalization (`-18 LUFS`) in [audio.py](../backend/app/pipeline/audio.py).
- [x] Wire Celery `synthesize_book` & `synthesize_chapter` tasks ([tasks.py](../backend/app/workers/tasks.py)), plus `/api/tts/preview`, `/api/books/{id}/synthesize`, and `/api/chapters/{id}/synthesize` ([tts.py](../backend/app/api/tts.py)).
- [x] Add live **Preview Voice** audition control in [DiffWorkspace.tsx](../frontend/src/components/DiffWorkspace.tsx) and verify with 14/14 passing tests.

## Phase 4: Built-in Web Player & Audiobook Export ✅
- [x] Implement HTTP Range (`206 Partial Content`) chapter audio streaming, `PlaybackState` persistence, and stateless chapter synthesis in [playback.py](../backend/app/api/playback.py).
- [x] Implement on-demand **`M4B`** packaging (`FFmpeg` + `ffmetadata` chapter markers + cover art + MP4 tags) and **`MP3 ZIP`** export with cache reuse in [exporter.py](../backend/app/pipeline/exporter.py).
- [x] Build persistent Built-in Web Audiobook Player ([AudiobookPlayer.tsx](../frontend/src/components/AudiobookPlayer.tsx)) with Play/Pause, ±15s/30s skip, seek scrubber, speed `0.75x–2.0x`, chapter navigation, auto-resume, and download.
- [x] Fix Studio viewport grid scroll containment (all chapters & bottom controls always scrollable/visible) and original PDF filename fallback; verified with 18/18 tests.

## Phase 5: Hardening, Observability & Portfolio Polish ✅
- [x] End-to-end integration test across the full PDF → Stage 1 → Stage 2 TTS → Audiobook Export lifecycle ([test_e2e_pdf_to_audiobook.py](../backend/tests/test_e2e_pdf_to_audiobook.py)).
- [x] Structured HTTP request logging middleware ([main.py](../backend/app/main.py)) and graceful Celery job cancellation (`POST /api/jobs/{id}/cancel` in [jobs.py](../backend/app/api/jobs.py)).
- [x] One-command Kokoro-82M weight downloader ([download_kokoro.py](../scripts/download_kokoro.py)) and auto-resolving local vs. Docker storage paths ([config.py](../backend/app/config.py)).
- [x] Portfolio-grade [README.md](../README.md) with Mermaid architecture diagram, local & Docker setup guides, and verification commands.
