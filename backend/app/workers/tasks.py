import json
import uuid
from datetime import UTC, datetime

import redis

from app.config import get_settings
from app.db.models import (
    Book,
    BookStatus,
    Chapter,
    ChapterAudioStatus,
    Export,
    Job,
    JobStatus,
)
from app.db.session import SessionLocal
from app.pipeline.audio import synthesize_chapter_audio
from app.pipeline.prepare import run_stage1_pipeline
from app.providers.llm.ollama import OllamaLLMProvider
from app.providers.storage.local import LocalStorageBackend
from app.providers.tts.kokoro import KokoroONNXProvider
from app.workers.celery_app import celery_app

settings = get_settings()


def publish_job_progress(
    job_id: str,
    stage: str,
    progress_pct: float,
    message: str = "",
) -> None:
    """Publish structured progress events to Redis Pub/Sub for SSE consumers."""
    client = redis.Redis.from_url(settings.redis_url)
    payload = {
        "job_id": job_id,
        "stage": stage,
        "progress_pct": round(progress_pct, 2),
        "message": message,
        "timestamp": datetime.now(UTC).isoformat(),
    }
    client.publish(f"job:{job_id}:events", json.dumps(payload))


@celery_app.task(name="app.workers.tasks.ping")
def ping() -> dict[str, str]:
    """Healthcheck task verifying end-to-end Celery + Redis worker execution."""
    return {
        "status": "pong",
        "timestamp": datetime.now(UTC).isoformat(),
    }


@celery_app.task(name="app.workers.tasks.prepare_book")
def prepare_book_task(book_id: str, job_id: str) -> dict[str, str | int]:
    """Stage 1 Celery task: extract PDF, detect chapters, clean text, and save for Studio review."""
    db = SessionLocal()
    storage = LocalStorageBackend(settings.data_dir)
    book_uuid = uuid.UUID(book_id)
    job_uuid = uuid.UUID(job_id)

    try:
        book = db.get(Book, book_uuid)
        job = db.get(Job, job_uuid)
        if book is None or job is None:
            return {"status": "missing_records", "book_id": book_id, "job_id": job_id}

        book.status = BookStatus.PREPARING
        job.status = JobStatus.RUNNING
        job.started_at = datetime.now(UTC)
        job.current_stage = "starting"
        db.commit()

        llm_provider = OllamaLLMProvider(
            base_url=settings.ollama_base_url,
            model=settings.ollama_model,
            timeout=settings.ollama_timeout_seconds,
        )

        def on_progress(stage: str, pct: float, msg: str) -> None:
            job.current_stage = stage
            job.progress_pct = round(pct, 2)
            db.commit()
            publish_job_progress(job_id, stage, pct, msg)

        pdf_path = storage.resolve_path(book.source_pdf_path)
        result = run_stage1_pipeline(
            pdf_path=pdf_path,
            llm_provider=llm_provider,
            progress_cb=on_progress,
        )

        if result.cover_image_bytes:
            cover_rel = f"{book_id}/cover.jpg"
            storage.save_bytes(cover_rel, result.cover_image_bytes)
            book.cover_image_path = cover_rel

        if not book.author and result.author:
            book.author = result.author
        book.page_count = result.page_count
        book.settings = {
            **(book.settings or {}),
            "stripped_header_footer_blocks": result.stripped_header_footer_blocks,
            "ocr_pages": result.ocr_pages,
            "ocr_needed_pages": result.ocr_needed_pages,
        }

        # Replace any prior draft chapters on re-prepare
        db.query(Chapter).filter(Chapter.book_id == book.id).delete()
        for ch in result.chapters:
            db.add(
                Chapter(
                    book_id=book.id,
                    order_index=ch.order_index,
                    title=ch.title,
                    section_type=ch.section_type,
                    is_enabled=ch.is_enabled,
                    start_page=ch.start_page,
                    end_page=ch.end_page,
                    raw_text=ch.raw_text,
                    cleaned_text=ch.cleaned_text,
                    cleaning_report={
                        **ch.cleaning_report.to_dict(),
                        "has_ocr_pages": ch.has_ocr_pages,
                    },
                )
            )

        book.status = BookStatus.REVIEW
        job.status = JobStatus.COMPLETED
        job.progress_pct = 100.0
        job.current_stage = "stage1_complete"
        job.completed_at = datetime.now(UTC)
        db.commit()

        publish_job_progress(job_id, "stage1_complete", 100.0, "Ready for Studio review")
        return {"status": "completed", "book_id": book_id, "chapters": len(result.chapters)}

    except Exception as exc:
        db.rollback()
        book = db.get(Book, book_uuid)
        job = db.get(Job, job_uuid)
        if book is not None:
            book.status = BookStatus.FAILED
        if job is not None:
            job.status = JobStatus.FAILED
            job.error_message = str(exc)
            job.completed_at = datetime.now(UTC)
        db.commit()
        publish_job_progress(job_id, "failed", 0.0, str(exc))
        raise
    finally:
        db.close()


def _synthesize_single_chapter(
    db,
    storage: LocalStorageBackend,
    tts_provider: KokoroONNXProvider,
    book: Book,
    chapter: Chapter,
    job: Job,
    base_pct: float,
    span_pct: float,
) -> None:
    chapter.audio_status = ChapterAudioStatus.SYNTHESIZING
    db.commit()

    rel_audio = f"{book.id}/chapters/{chapter.id}.m4a"
    out_path = storage.resolve_path(rel_audio)
    checkpoint_dir = storage.resolve_path(f"{book.id}/checkpoints/{chapter.id}")

    def on_chunk(done: int, total: int) -> None:
        pct = base_pct + (done / max(1, total)) * span_pct
        job.progress_pct = round(pct, 2)
        job.current_stage = f"synthesizing:{chapter.title}"
        db.commit()
        publish_job_progress(
            str(job.id),
            "synthesizing_chapter",
            pct,
            f"{chapter.title} ({done}/{total} chunks)",
        )

    result = synthesize_chapter_audio(
        chapter_title=chapter.title,
        cleaned_text=chapter.cleaned_text,
        tts_provider=tts_provider,
        voice_id=book.voice_id,
        speed=book.speech_rate,
        output_path=out_path,
        checkpoint_dir=checkpoint_dir,
        progress_cb=on_chunk,
    )

    final_rel = str(result.output_path.relative_to(storage.root_dir))
    chapter.audio_path = final_rel
    chapter.duration_ms = result.duration_ms
    chapter.audio_status = ChapterAudioStatus.READY
    db.query(Export).filter(Export.book_id == book.id).update({"is_stale": True})
    db.commit()


@celery_app.task(name="app.workers.tasks.synthesize_book")
def synthesize_book_task(book_id: str, job_id: str) -> dict[str, str | int]:
    """Stage 2 Celery task: synthesize & master all enabled chapters with resumable checkpoints."""
    db = SessionLocal()
    storage = LocalStorageBackend(settings.data_dir)
    book_uuid = uuid.UUID(book_id)
    job_uuid = uuid.UUID(job_id)

    try:
        book = db.get(Book, book_uuid)
        job = db.get(Job, job_uuid)
        if book is None or job is None:
            return {"status": "missing_records", "book_id": book_id, "job_id": job_id}

        book.status = BookStatus.SYNTHESIZING
        job.status = JobStatus.RUNNING
        job.started_at = datetime.now(UTC)
        db.commit()

        enabled_chapters = (
            db.query(Chapter)
            .filter(Chapter.book_id == book.id, Chapter.is_enabled.is_(True))
            .order_by(Chapter.order_index)
            .all()
        )
        tts_provider = KokoroONNXProvider(
            model_path=settings.kokoro_model_path,
            voices_path=settings.kokoro_voices_path,
        )

        total = max(1, len(enabled_chapters))
        for idx, chapter in enumerate(enabled_chapters):
            base_pct = (idx / total) * 100.0
            span_pct = (1.0 / total) * 100.0
            _synthesize_single_chapter(
                db, storage, tts_provider, book, chapter, job, base_pct, span_pct
            )

        book.status = BookStatus.READY
        job.status = JobStatus.COMPLETED
        job.progress_pct = 100.0
        job.current_stage = "stage2_complete"
        job.completed_at = datetime.now(UTC)
        db.commit()
        publish_job_progress(job_id, "stage2_complete", 100.0, "Audiobook synthesis complete")
        return {"status": "completed", "book_id": book_id, "chapters": len(enabled_chapters)}

    except Exception as exc:
        db.rollback()
        book = db.get(Book, book_uuid)
        job = db.get(Job, job_uuid)
        if book is not None:
            book.status = BookStatus.FAILED
        if job is not None:
            job.status = JobStatus.FAILED
            job.error_message = str(exc)
            job.completed_at = datetime.now(UTC)
        db.commit()
        publish_job_progress(job_id, "failed", 0.0, str(exc))
        raise
    finally:
        db.close()


@celery_app.task(name="app.workers.tasks.synthesize_chapter")
def synthesize_chapter_task(chapter_id: str, job_id: str) -> dict[str, str]:
    """Re-synthesize & master a single edited chapter without regenerating the rest of the book."""
    db = SessionLocal()
    storage = LocalStorageBackend(settings.data_dir)
    chapter_uuid = uuid.UUID(chapter_id)
    job_uuid = uuid.UUID(job_id)

    try:
        chapter = db.get(Chapter, chapter_uuid)
        job = db.get(Job, job_uuid)
        if chapter is None or job is None:
            return {"status": "missing_records", "chapter_id": chapter_id}

        book = db.get(Book, chapter.book_id)
        if book is None:
            return {"status": "missing_book", "chapter_id": chapter_id}

        job.status = JobStatus.RUNNING
        job.started_at = datetime.now(UTC)
        db.commit()

        tts_provider = KokoroONNXProvider(
            model_path=settings.kokoro_model_path,
            voices_path=settings.kokoro_voices_path,
        )
        _synthesize_single_chapter(db, storage, tts_provider, book, chapter, job, 0.0, 100.0)

        job.status = JobStatus.COMPLETED
        job.progress_pct = 100.0
        job.current_stage = "stage2_complete"
        job.completed_at = datetime.now(UTC)
        db.commit()
        publish_job_progress(job_id, "stage2_complete", 100.0, f"Chapter '{chapter.title}' ready")
        return {"status": "completed", "chapter_id": chapter_id}
    except Exception as exc:
        db.rollback()
        chapter = db.get(Chapter, chapter_uuid)
        job = db.get(Job, job_uuid)
        if chapter is not None:
            chapter.audio_status = ChapterAudioStatus.FAILED
        if job is not None:
            job.status = JobStatus.FAILED
            job.error_message = str(exc)
            job.completed_at = datetime.now(UTC)
        db.commit()
        publish_job_progress(job_id, "failed", 0.0, str(exc))
        raise
    finally:
        db.close()
