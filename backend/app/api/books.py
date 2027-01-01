from __future__ import annotations

import base64
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import (
    Book,
    BookStatus,
    Chapter,
    ChapterAudioStatus,
    Job,
    JobStatus,
    JobType,
    SectionType,
)
from app.db.session import get_db
from app.pipeline.cleaner import CleaningOptions
from app.pipeline.prepare import run_stage1_pipeline
from app.providers.llm.ollama import OllamaLLMProvider
from app.providers.storage.local import LocalStorageBackend
from app.workers.tasks import prepare_book_task

router = APIRouter(tags=["books"])


class BookOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    author: str | None
    status: BookStatus
    page_count: int | None
    voice_id: str
    speech_rate: float
    settings: dict
    created_at: datetime


class BookCreateResponse(BaseModel):
    book: BookOut
    job_id: uuid.UUID


class ChapterOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    book_id: uuid.UUID
    order_index: int
    title: str
    section_type: SectionType
    is_enabled: bool
    start_page: int | None
    end_page: int | None
    raw_text: str
    cleaned_text: str
    cleaning_report: dict
    audio_status: ChapterAudioStatus
    duration_ms: int | None


class ChapterUpdateIn(BaseModel):
    title: str | None = None
    is_enabled: bool | None = None
    cleaned_text: str | None = None


@router.post("/books", response_model=BookCreateResponse, status_code=201)
async def upload_book(
    file: Annotated[UploadFile, File(...)],
    db: Annotated[Session, Depends(get_db)],
    title: Annotated[str | None, Form()] = None,
    author: Annotated[str | None, Form()] = None,
) -> BookCreateResponse:
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")

    pdf_bytes = await file.read()
    if not pdf_bytes.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="Uploaded file is not a valid PDF.")

    settings = get_settings()
    storage = LocalStorageBackend(settings.data_dir)

    book_id = uuid.uuid4()
    rel_path = f"{book_id}/source.pdf"
    storage.save_bytes(rel_path, pdf_bytes)

    derived_title = (title or "").strip() or Path(file.filename).stem
    book = Book(
        id=book_id,
        title=derived_title,
        author=(author or "").strip() or None,
        status=BookStatus.UPLOADED,
        source_pdf_path=rel_path,
        voice_id=settings.kokoro_default_voice,
    )
    job = Job(
        book_id=book_id,
        job_type=JobType.PREPARE,
        status=JobStatus.QUEUED,
        current_stage="queued",
    )
    db.add(book)
    db.add(job)
    db.commit()
    db.refresh(book)
    db.refresh(job)

    async_result = prepare_book_task.delay(str(book.id), str(job.id))
    job.celery_task_id = async_result.id
    db.commit()

    return BookCreateResponse(book=BookOut.model_validate(book), job_id=job.id)


@router.get("/books", response_model=list[BookOut])
def list_books(db: Annotated[Session, Depends(get_db)]) -> list[BookOut]:
    rows = db.scalars(select(Book).order_by(Book.created_at.desc())).all()
    return [BookOut.model_validate(row) for row in rows]


@router.get("/books/{book_id}", response_model=BookOut)
def get_book(book_id: uuid.UUID, db: Annotated[Session, Depends(get_db)]) -> BookOut:
    book = db.get(Book, book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found.")
    return BookOut.model_validate(book)


@router.get("/books/{book_id}/chapters", response_model=list[ChapterOut])
def list_chapters(
    book_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
) -> list[ChapterOut]:
    book = db.get(Book, book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found.")
    rows = db.scalars(
        select(Chapter).where(Chapter.book_id == book_id).order_by(Chapter.order_index)
    ).all()
    return [ChapterOut.model_validate(row) for row in rows]


@router.patch("/chapters/{chapter_id}", response_model=ChapterOut)
def update_chapter(
    chapter_id: uuid.UUID,
    payload: ChapterUpdateIn,
    db: Annotated[Session, Depends(get_db)],
) -> ChapterOut:
    chapter = db.get(Chapter, chapter_id)
    if chapter is None:
        raise HTTPException(status_code=404, detail="Chapter not found.")

    if payload.title is not None:
        chapter.title = payload.title.strip() or chapter.title
    if payload.is_enabled is not None:
        chapter.is_enabled = payload.is_enabled
    if payload.cleaned_text is not None and payload.cleaned_text != chapter.cleaned_text:
        chapter.cleaned_text = payload.cleaned_text
        if chapter.audio_status == ChapterAudioStatus.READY:
            chapter.audio_status = ChapterAudioStatus.STALE

    db.commit()
    db.refresh(chapter)
    return ChapterOut.model_validate(chapter)


class ChapterReorderIn(BaseModel):
    chapter_ids: list[uuid.UUID]


class ChapterMergeIn(BaseModel):
    first_chapter_id: uuid.UUID
    second_chapter_id: uuid.UUID


@router.post("/books/{book_id}/chapters/reorder", response_model=list[ChapterOut])
def reorder_chapters(
    book_id: uuid.UUID,
    payload: ChapterReorderIn,
    db: Annotated[Session, Depends(get_db)],
) -> list[ChapterOut]:
    chapters = db.scalars(
        select(Chapter).where(Chapter.book_id == book_id).order_by(Chapter.order_index)
    ).all()
    by_id = {ch.id: ch for ch in chapters}
    if len(payload.chapter_ids) != len(chapters) or set(payload.chapter_ids) != set(by_id.keys()):
        raise HTTPException(status_code=400, detail="chapter_ids must match all book chapters.")

    for idx, cid in enumerate(payload.chapter_ids):
        by_id[cid].order_index = idx
    db.commit()
    ordered = [by_id[cid] for cid in payload.chapter_ids]
    return [ChapterOut.model_validate(ch) for ch in ordered]


@router.post("/books/{book_id}/chapters/merge", response_model=ChapterOut)
def merge_chapters(
    book_id: uuid.UUID,
    payload: ChapterMergeIn,
    db: Annotated[Session, Depends(get_db)],
) -> ChapterOut:
    first = db.get(Chapter, payload.first_chapter_id)
    second = db.get(Chapter, payload.second_chapter_id)
    if first is None or second is None or first.book_id != book_id or second.book_id != book_id:
        raise HTTPException(status_code=404, detail="Chapters not found for this book.")

    first.raw_text = f"{first.raw_text}\n\n{second.raw_text}".strip()
    first.cleaned_text = f"{first.cleaned_text}\n\n{second.cleaned_text}".strip()
    first.end_page = second.end_page or first.end_page
    if first.audio_status == ChapterAudioStatus.READY:
        first.audio_status = ChapterAudioStatus.STALE

    db.delete(second)
    db.commit()
    db.refresh(first)
    return ChapterOut.model_validate(first)


@router.post("/pipeline/analyze", tags=["pipeline"])
async def analyze_pdf_stateless(
    file: Annotated[UploadFile, File(...)],
    enable_ai_repair: Annotated[bool, Form()] = False,
) -> dict:
    """Stateless Stage 1 endpoint: full extraction, chapter detection & 3-pass cleaning for instant Studio review."""
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")

    pdf_bytes = await file.read()
    if not pdf_bytes.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="Uploaded file is not a valid PDF.")

    settings = get_settings()
    llm_provider = (
        OllamaLLMProvider(
            base_url=settings.ollama_base_url,
            model=settings.ollama_model,
            timeout=settings.ollama_timeout_seconds,
        )
        if enable_ai_repair
        else None
    )

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=True) as tmp:
        tmp.write(pdf_bytes)
        tmp.flush()
        result = run_stage1_pipeline(
            pdf_path=Path(tmp.name),
            llm_provider=llm_provider,
            cleaning_options=CleaningOptions(enable_ai_repair=enable_ai_repair),
            fallback_title=Path(file.filename).stem,
        )

    cover_data_url: str | None = None
    if result.cover_image_bytes:
        encoded = base64.b64encode(result.cover_image_bytes).decode("ascii")
        cover_data_url = f"data:image/jpeg;base64,{encoded}"

    return {
        "id": str(uuid.uuid4()),
        "title": result.title,
        "author": result.author,
        "page_count": result.page_count,
        "cover_data_url": cover_data_url,
        "stripped_header_footer_blocks": result.stripped_header_footer_blocks,
        "ocr_pages": result.ocr_pages,
        "ocr_needed_pages": result.ocr_needed_pages,
        "chapters": [
            {
                "id": str(uuid.uuid4()),
                "order_index": ch.order_index,
                "title": ch.title,
                "section_type": ch.section_type.value,
                "is_enabled": ch.is_enabled,
                "start_page": ch.start_page,
                "end_page": ch.end_page,
                "word_count": len(ch.cleaned_text.split()),
                "raw_text": ch.raw_text,
                "cleaned_text": ch.cleaned_text,
                "has_ocr_pages": ch.has_ocr_pages,
                "cleaning_report": ch.cleaning_report.to_dict(),
            }
            for ch in result.chapters
        ],
    }
