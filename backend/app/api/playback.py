from __future__ import annotations

import mimetypes
import tempfile
import uuid
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.tts import get_tts_provider
from app.config import get_settings
from app.db.models import (
    Book,
    Chapter,
    ChapterAudioStatus,
    Export,
    ExportFormat,
    PlaybackState,
)
from app.db.session import get_db
from app.pipeline.audio import synthesize_chapter_audio
from app.pipeline.exporter import ChapterExportItem, export_m4b, export_mp3_zip
from app.providers.storage.local import LocalStorageBackend
from app.providers.tts.base import TTSProvider

router = APIRouter(tags=["playback-export"])

CHUNK_SIZE = 64 * 1024  # 64 KB streaming chunks


class PlaybackStateIn(BaseModel):
    current_chapter_id: uuid.UUID | None = None
    position_ms: int = Field(default=0, ge=0)
    playback_speed: float = Field(default=1.0, ge=0.5, le=2.5)


class PlaybackStateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    book_id: uuid.UUID
    current_chapter_id: uuid.UUID | None
    position_ms: int
    playback_speed: float
    updated_at: datetime


class ExportCreateIn(BaseModel):
    format: ExportFormat = ExportFormat.M4B


class ExportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    book_id: uuid.UUID
    format: ExportFormat
    file_size_bytes: int
    is_stale: bool
    created_at: datetime


class StatelessChapterSynthesizeIn(BaseModel):
    chapter_title: str = Field(default="", max_length=512)
    cleaned_text: str = Field(min_length=1)
    voice_id: str = Field(default="af_heart")
    speed: float = Field(default=1.0, ge=0.5, le=2.0)


def parse_range_header(range_header: str, file_size: int) -> tuple[int, int]:
    """Parse an HTTP Range header ('bytes=start-end') into inclusive (start, end) offsets."""
    if not range_header.startswith("bytes="):
        raise ValueError("Invalid Range unit")

    spec = range_header[6:].split(",")[0].strip()
    start_str, _, end_str = spec.partition("-")

    if not start_str and not end_str:
        raise ValueError("Empty Range spec")

    if not start_str:
        # Suffix byte range: bytes=-500
        suffix = int(end_str)
        if suffix <= 0:
            raise ValueError("Invalid suffix range")
        start = max(0, file_size - suffix)
        end = file_size - 1
    else:
        start = int(start_str)
        end = int(end_str) if end_str else file_size - 1

    if start < 0 or start >= file_size or end < start:
        raise ValueError("Range out of bounds")

    end = min(end, file_size - 1)
    return start, end


def stream_file_range(
    file_path: Path,
    range_header: str | None,
    media_type: str | None = None,
) -> StreamingResponse:
    """Stream an audio file with full HTTP 206 Partial Content Range support."""
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Audio file not found.")

    file_size = file_path.stat().st_size
    resolved_type = media_type or mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"

    if range_header is None:
        def _iter_full() -> Iterator[bytes]:
            with file_path.open("rb") as fh:
                while chunk := fh.read(CHUNK_SIZE):
                    yield chunk

        return StreamingResponse(
            _iter_full(),
            status_code=200,
            media_type=resolved_type,
            headers={
                "Accept-Ranges": "bytes",
                "Content-Length": str(file_size),
            },
        )

    try:
        start, end = parse_range_header(range_header, file_size)
    except ValueError as exc:
        raise HTTPException(
            status_code=416,
            detail="Requested range not satisfiable.",
            headers={"Content-Range": f"bytes */{file_size}"},
        ) from exc

    content_length = end - start + 1

    def _iter_range() -> Iterator[bytes]:
        with file_path.open("rb") as fh:
            fh.seek(start)
            remaining = content_length
            while remaining > 0:
                data = fh.read(min(CHUNK_SIZE, remaining))
                if not data:
                    break
                remaining -= len(data)
                yield data

    return StreamingResponse(
        _iter_range(),
        status_code=206,
        media_type=resolved_type,
        headers={
            "Accept-Ranges": "bytes",
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Content-Length": str(content_length),
        },
    )


@router.get("/chapters/{chapter_id}/audio")
def stream_chapter_audio(
    chapter_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    range_header: Annotated[str | None, Header(alias="Range")] = None,
) -> StreamingResponse:
    chapter = db.get(Chapter, chapter_id)
    if chapter is None or not chapter.audio_path:
        raise HTTPException(status_code=404, detail="Chapter audio not available yet.")

    settings = get_settings()
    storage = LocalStorageBackend(settings.data_dir)
    audio_path = storage.resolve_path(chapter.audio_path)

    media_type = "audio/mp4" if audio_path.suffix.lower() in {".m4a", ".m4b"} else None
    return stream_file_range(audio_path, range_header, media_type=media_type)


@router.get("/books/{book_id}/playback", response_model=PlaybackStateOut)
def get_playback_state(
    book_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
) -> PlaybackStateOut:
    state = db.get(PlaybackState, book_id)
    if state is None:
        book = db.get(Book, book_id)
        if book is None:
            raise HTTPException(status_code=404, detail="Book not found.")
        state = PlaybackState(book_id=book_id, position_ms=0, playback_speed=1.0)
        db.add(state)
        db.commit()
        db.refresh(state)
    return PlaybackStateOut.model_validate(state)


@router.put("/books/{book_id}/playback", response_model=PlaybackStateOut)
def update_playback_state(
    book_id: uuid.UUID,
    payload: PlaybackStateIn,
    db: Annotated[Session, Depends(get_db)],
) -> PlaybackStateOut:
    book = db.get(Book, book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found.")

    state = db.get(PlaybackState, book_id)
    if state is None:
        state = PlaybackState(book_id=book_id)
        db.add(state)

    state.current_chapter_id = payload.current_chapter_id
    state.position_ms = payload.position_ms
    state.playback_speed = payload.playback_speed
    db.commit()
    db.refresh(state)
    return PlaybackStateOut.model_validate(state)


@router.post("/books/{book_id}/exports", response_model=ExportOut, status_code=201)
def create_export(
    book_id: uuid.UUID,
    payload: ExportCreateIn,
    db: Annotated[Session, Depends(get_db)],
) -> ExportOut:
    book = db.get(Book, book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found.")

    # Reuse cached non-stale export if already built
    existing = db.scalar(
        select(Export).where(
            Export.book_id == book_id,
            Export.format == payload.format,
            Export.is_stale.is_(False),
        )
    )
    settings = get_settings()
    storage = LocalStorageBackend(settings.data_dir)
    if existing is not None and storage.exists(existing.file_path):
        return ExportOut.model_validate(existing)

    ready_chapters = db.scalars(
        select(Chapter)
        .where(
            Chapter.book_id == book_id,
            Chapter.is_enabled.is_(True),
            Chapter.audio_status == ChapterAudioStatus.READY,
            Chapter.audio_path.is_not(None),
        )
        .order_by(Chapter.order_index)
    ).all()

    if not ready_chapters:
        raise HTTPException(
            status_code=400,
            detail="No synthesized chapters ready for export. Run synthesis first.",
        )

    export_items = [
        ChapterExportItem(
            order_index=ch.order_index,
            title=ch.title,
            audio_path=storage.resolve_path(ch.audio_path or ""),
            duration_ms=ch.duration_ms or 1000,
        )
        for ch in ready_chapters
    ]

    slug = "".join(c if c.isalnum() or c in {"-", "_"} else "_" for c in book.title)[:60] or str(book.id)
    if payload.format == ExportFormat.M4B:
        rel_out = f"{book.id}/exports/{slug}.m4b"
        out_path = storage.resolve_path(rel_out)
        cover_path = storage.resolve_path(book.cover_image_path) if book.cover_image_path else None
        try:
            export_m4b(book.title, book.author, book.voice_id, export_items, out_path, cover_path)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
    else:
        rel_out = f"{book.id}/exports/{slug}_mp3.zip"
        out_path = storage.resolve_path(rel_out)
        export_mp3_zip(book.title, book.author, export_items, out_path)

    record = Export(
        book_id=book.id,
        format=payload.format,
        file_path=rel_out,
        file_size_bytes=out_path.stat().st_size,
        is_stale=False,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return ExportOut.model_validate(record)


@router.get("/exports/{export_id}/download")
def download_export(
    export_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
) -> FileResponse:
    record = db.get(Export, export_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Export not found.")

    settings = get_settings()
    storage = LocalStorageBackend(settings.data_dir)
    path = storage.resolve_path(record.file_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Export file missing on disk.")

    media_type = "audio/mp4" if record.format == ExportFormat.M4B else "application/zip"
    return FileResponse(path=path, filename=path.name, media_type=media_type)


@router.post("/pipeline/synthesize-chapter", tags=["pipeline"])
def synthesize_chapter_stateless(
    payload: StatelessChapterSynthesizeIn,
    tts_provider: Annotated[TTSProvider, Depends(get_tts_provider)],
) -> Response:
    """Stateless single-chapter synthesis for instant Web Player listening without Postgres/Redis."""
    with tempfile.TemporaryDirectory() as tmpdir:
        out_target = Path(tmpdir) / "chapter.m4a"
        try:
            result = synthesize_chapter_audio(
                chapter_title=payload.chapter_title,
                cleaned_text=payload.cleaned_text,
                tts_provider=tts_provider,
                voice_id=payload.voice_id,
                speed=payload.speed,
                output_path=out_target,
            )
        except (FileNotFoundError, RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        audio_bytes = result.output_path.read_bytes()
        media_type = "audio/mp4" if result.output_path.suffix == ".m4a" else "audio/wav"
        return Response(
            content=audio_bytes,
            media_type=media_type,
            headers={"X-Duration-Ms": str(result.duration_ms)},
        )


@router.post("/pipeline/export-audiobook", tags=["pipeline"])
async def export_audiobook_stateless(
    book_title: Annotated[str, Form()],
    chapter_titles: Annotated[list[str], Form()],
    durations_ms: Annotated[list[int], Form()],
    files: Annotated[list[UploadFile], File(...)],
    export_format: Annotated[str, Form()] = "MP3_ZIP",
    author: Annotated[str | None, Form()] = None,
) -> Response:
    """Package synthesized chapter audio files into a downloadable ZIP or M4B audiobook."""
    if not files or len(files) != len(chapter_titles):
        raise HTTPException(status_code=400, detail="Files and chapter titles must match.")

    safe_slug = "".join(c if c.isalnum() or c in {"-", "_"} else "_" for c in book_title)[:60] or "audiobook"

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        items: list[ChapterExportItem] = []

        for idx, (upload, title, dur) in enumerate(zip(files, chapter_titles, durations_ms)):
            ext = Path(upload.filename or "chapter.wav").suffix or ".wav"
            ch_path = tmp / f"in_{idx:03d}{ext}"
            ch_path.write_bytes(await upload.read())
            items.append(
                ChapterExportItem(
                    order_index=idx,
                    title=title,
                    audio_path=ch_path,
                    duration_ms=max(1, dur),
                )
            )

        if export_format.upper() == "M4B":
            out_path = tmp / f"{safe_slug}.m4b"
            try:
                export_m4b(book_title, author, None, items, out_path)
            except FileNotFoundError as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            return Response(
                content=out_path.read_bytes(),
                media_type="audio/mp4",
                headers={"Content-Disposition": f'attachment; filename="{safe_slug}.m4b"'},
            )

        out_zip = tmp / f"{safe_slug}_audiobook.zip"
        export_mp3_zip(book_title, author, items, out_zip)
        return Response(
            content=out_zip.read_bytes(),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{safe_slug}_audiobook.zip"'},
        )
