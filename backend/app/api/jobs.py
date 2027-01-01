from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncGenerator
from datetime import datetime
from typing import Annotated

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Job, JobStatus, JobType
from app.db.session import get_db
from app.workers.celery_app import celery_app

router = APIRouter(prefix="/jobs", tags=["jobs"])


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    book_id: uuid.UUID
    job_type: JobType
    status: JobStatus
    progress_pct: float
    current_stage: str | None
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


@router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: uuid.UUID, db: Annotated[Session, Depends(get_db)]) -> JobOut:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return JobOut.model_validate(job)


@router.post("/{job_id}/cancel", response_model=JobOut)
def cancel_job(job_id: uuid.UUID, db: Annotated[Session, Depends(get_db)]) -> JobOut:
    """Gracefully cancel a queued or running Celery job."""
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.status in {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED}:
        return JobOut.model_validate(job)

    if job.celery_task_id:
        celery_app.control.revoke(job.celery_task_id, terminate=True)

    job.status = JobStatus.CANCELLED
    job.current_stage = "cancelled"
    db.commit()
    db.refresh(job)
    return JobOut.model_validate(job)


@router.get("/{job_id}/events")
async def stream_job_events(job_id: uuid.UUID) -> StreamingResponse:
    """Stream real-time Celery worker progress events via Server-Sent Events (SSE)."""
    settings = get_settings()
    channel = f"job:{job_id}:events"

    async def event_generator() -> AsyncGenerator[str, None]:
        client = aioredis.from_url(settings.redis_url, decode_responses=True)
        pubsub = client.pubsub()
        await pubsub.subscribe(channel)
        try:
            yield f"event: connected\ndata: {json.dumps({'job_id': str(job_id)})}\n\n"
            while True:
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=15.0)
                if msg is None:
                    yield ": keep-alive\n\n"
                    await asyncio.sleep(0.1)
                    continue
                data = msg["data"]
                yield f"event: progress\ndata: {data}\n\n"
                try:
                    parsed = json.loads(data)
                    if parsed.get("stage") in {"stage1_complete", "stage2_complete", "failed"}:
                        break
                except json.JSONDecodeError:
                    pass
        finally:
            await pubsub.unsubscribe(channel)
            await pubsub.aclose()
            await client.aclose()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
