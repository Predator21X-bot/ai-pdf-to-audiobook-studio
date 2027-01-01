# AI PDF-to-Audiobook Studio

A self-hosted, local-first personal studio that converts digital-native PDFs into natural-sounding, chaptered audiobooks (**`M4B`** & **`MP3 ZIP`**) with a built-in web player—running at **\$0 recurring API cost** using local **Ollama** and **Kokoro-82M** behind clean, cloud-pluggable provider interfaces.

---

## UI Preview

### Studio Review Workspace, Fidelity Diff & Built-in Web Player
![Studio Review Workspace and Web Audiobook Player](docs/assets/studio-review-player.png)

### Upload & Local AI Pipeline Landing View
![PDF Upload Dropzone](docs/assets/upload-studio.png)

---

## Key Engineering Highlights

- **Layout-Aware PDF Extraction + Quality Gate (`PyMuPDF`):** Extracts bounding boxes, font hierarchy, embedded outlines, and Page 1 cover art; deterministically strips repeating headers, footers, and page numbers; routes image-only or garbled pages to a pluggable `OCRProvider` seam.
- **3-Pass AI Text Cleaning with Automated Fidelity Guardrail:**
  1. *Deterministic Normalizer:* Fixes ligatures (`ﬁ`→`fi`), cross-line hyphenation, hard line wraps, inline citations, and URLs with 100% verbatim fidelity.
  2. *Selective Local LLM Repair:* Anomaly scorer routes only damaged paragraphs to local Ollama.
  3. *Automated Fidelity Guardrail:* Checks length ratio, token retention, and sequence similarity—automatically reverting any hallucinated or paraphrased LLM output and highlighting edits in a Side-by-Side Diff Studio.
- **Cascading Chapter Detection:** Embedded PDF Outline → Typography/Regex Clustering → Lightweight LLM Front/Back-Matter Classification (auto-unchecking Copyright, TOC, Index, References) + ~15-minute fallback splitting for chapterless PDFs.
- **Resumable Kokoro-82M Synthesis & FFmpeg Mastering:** Sentence-aware chunking with abbreviation protection and natural pause hierarchy, chunk-level WAV checkpointing, and EBU R128 (`-18 LUFS`) loudness normalization.
- **Built-in Web Audiobook Player & Native Export:** HTTP `206 Partial Content` byte-range streaming, playback speed (`0.75x–2.0x`), auto-resume, chaptered **`M4B`** (`FFMETADATA1` + cover art), and numbered **`MP3 ZIP`** export.

---

## Architecture Overview

```mermaid
flowchart LR
    A[PDF Upload] --> B[1. PyMuPDF Layout Extractor + Quality Gate]
    B --> C[2. Cascading Chapter Detector]
    C --> D[3. 3-Pass Cleaner + Fidelity Guardrail]
    D --> E[Studio Review UI - Diff & Chapter Manager]
    E --> F[4. Sentence Chunker + Kokoro-82M TTS]
    F --> G[5. FFmpeg EBU R128 Mastering]
    G --> H[Web Player - HTTP 206 Range]
    G --> I[M4B & MP3 ZIP Export]
```

## Documentation

- [Product Requirements (PRD)](docs/PRD.md)
- [System Architecture & ERD](docs/ARCHITECTURE.md)
- [Architecture Decision Records (ADR-001 to ADR-010)](docs/DECISIONS.md)
- [Implementation Roadmap](docs/ROADMAP.md)

---

## Quick Start

### 1. Download Kokoro-82M Voice Weights (~337 MB total)
```bash
python3 scripts/download_kokoro.py
```
This downloads `kokoro-v1.0.onnx` (~310 MB) and `voices-v1.0.bin` (~27 MB) into `./data/models/`.

### 2A. Run Locally on macOS (No Docker Required)
```bash
# Terminal 1 — Backend API (install TTS extras once if you want live Kokoro audio)
cd backend
uv pip install -e ".[tts,dev]"
.venv/bin/uvicorn app.main:app --reload --port 8000

# Terminal 2 — Frontend Studio UI
cd frontend
npm run dev
```
Open **`http://localhost:5173`** for the Studio UI and **`http://localhost:8000/docs`** for Swagger API docs.

### 2B. Run Full Production Stack (Docker Compose)
```bash
cp .env.example .env
ollama pull qwen2.5:7b          # optional: local LLM on host macOS Metal GPU
docker compose up --build
```
Starts `web`, `api`, `worker` (Celery), `postgres`, and `redis` with `FFmpeg` pre-installed.

---

## Running Tests & Quality Checks

```bash
# Backend lint + full unit & E2E test suite
cd backend && .venv/bin/ruff check app tests && .venv/bin/pytest -v

# Frontend TypeScript & production bundle check
cd frontend && npm run build
```
