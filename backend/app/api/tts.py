from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Book, BookStatus, Chapter, Job, JobStatus, JobType
from app.db.session import get_db
from app.pipeline.audio import pcm_to_wav_bytes
from app.providers.tts.base import TTSProvider
from app.providers.tts.kokoro import DEFAULT_KOKORO_VOICES, KokoroONNXProvider
from app.workers.tasks import synthesize_book_task, synthesize_chapter_task

router = APIRouter(tags=["tts"])


class TTSPreviewIn(BaseModel):
    text: str = Field(min_length=1, max_length=600)
    voice_id: str = Field(default="af_heart")
    speed: float = Field(default=1.0, ge=0.5, le=2.0)


class SynthesizeRequestOut(BaseModel):
    book_id: uuid.UUID
    job_id: uuid.UUID
    status: str


def get_tts_provider() -> TTSProvider:
    settings = get_settings()
    return KokoroONNXProvider(
        model_path=settings.kokoro_model_path,
        voices_path=settings.kokoro_voices_path,
    )


@router.get("/tts/voices")
def list_tts_voices() -> list[dict[str, str]]:
    """Return available narrator voices from the active TTS provider."""
    return [
        {"id": v.id, "name": v.name, "language": v.language, "gender": v.gender}
        for v in DEFAULT_KOKORO_VOICES
    ]


@router.post("/tts/preview")
def preview_voice(
    payload: TTSPreviewIn,
    tts_provider: Annotated[TTSProvider, Depends(get_tts_provider)],
) -> Response:
    """Synthesize a short (~10-second) WAV sample for auditioning voice & speed in Studio."""
    snippet = payload.text.strip()[:350]
    try:
        audio = tts_provider.synthesize(snippet, voice_id=payload.voice_id, speed=payload.speed)
    except (FileNotFoundError, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    wav_bytes = pcm_to_wav_bytes(audio.pcm_bytes, audio.sample_rate)
    return Response(content=wav_bytes, media_type="audio/wav")


@router.post("/books/{book_id}/synthesize", response_model=SynthesizeRequestOut, status_code=202)
def trigger_book_synthesis(
    book_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
) -> SynthesizeRequestOut:
    book = db.get(Book, book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found.")

    job = Job(
        book_id=book.id,
        job_type=JobType.SYNTHESIZE_BOOK,
        status=JobStatus.QUEUED,
        current_stage="queued",
    )
    book.status = BookStatus.SYNTHESIZING
    db.add(job)
    db.commit()
    db.refresh(job)

    async_res = synthesize_book_task.delay(str(book.id), str(job.id))
    job.celery_task_id = async_res.id
    db.commit()

    return SynthesizeRequestOut(book_id=book.id, job_id=job.id, status="queued")


@router.post(
    "/chapters/{chapter_id}/synthesize",
    response_model=SynthesizeRequestOut,
    status_code=202,
)
def trigger_chapter_synthesis(
    chapter_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
) -> SynthesizeRequestOut:
    chapter = db.get(Chapter, chapter_id)
    if chapter is None:
        raise HTTPException(status_code=404, detail="Chapter not found.")

    job = Job(
        book_id=chapter.book_id,
        job_type=JobType.SYNTHESIZE_CHAPTER,
        status=JobStatus.QUEUED,
        current_stage="queued",
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    async_res = synthesize_chapter_task.delay(str(chapter.id), str(job.id))
    job.celery_task_id = async_res.id
    db.commit()

    return SynthesizeRequestOut(book_id=chapter.book_id, job_id=job.id, status="queued")
