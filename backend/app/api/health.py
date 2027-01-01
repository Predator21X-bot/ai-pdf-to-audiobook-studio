import shutil
import subprocess

import redis
from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.config import get_settings
from app.db.session import engine
from app.providers.llm.ollama import OllamaLLMProvider
from app.providers.tts.kokoro import KokoroONNXProvider

router = APIRouter(prefix="/health", tags=["health"])


class DependencyStatus(BaseModel):
    ok: bool
    detail: str


class ReadinessResponse(BaseModel):
    status: str
    dependencies: dict[str, DependencyStatus]


def _check_postgres() -> DependencyStatus:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return DependencyStatus(ok=True, detail="PostgreSQL connected")
    except (SQLAlchemyError, OSError) as exc:
        return DependencyStatus(ok=False, detail=f"PostgreSQL error: {exc}")


def _check_redis(redis_url: str) -> DependencyStatus:
    try:
        client = redis.Redis.from_url(redis_url, socket_connect_timeout=2.0)
        client.ping()
        return DependencyStatus(ok=True, detail="Redis connected")
    except (redis.RedisError, OSError) as exc:
        return DependencyStatus(ok=False, detail=f"Redis error: {exc}")


def _check_ffmpeg() -> DependencyStatus:
    binary = shutil.which("ffmpeg")
    if not binary:
        return DependencyStatus(ok=False, detail="ffmpeg binary not found in PATH")
    try:
        res = subprocess.run(
            [binary, "-version"],
            capture_output=True,
            text=True,
            timeout=3,
            check=True,
        )
        first_line = res.stdout.splitlines()[0] if res.stdout else "ffmpeg available"
        return DependencyStatus(ok=True, detail=first_line)
    except (subprocess.SubprocessError, OSError) as exc:
        return DependencyStatus(ok=False, detail=f"ffmpeg check failed: {exc}")


@router.get("")
def liveness() -> dict[str, str]:
    settings = get_settings()
    return {"status": "ok", "service": settings.app_name, "environment": settings.environment}


@router.get("/readiness", response_model=ReadinessResponse)
def readiness() -> ReadinessResponse:
    settings = get_settings()

    ollama = OllamaLLMProvider(
        base_url=settings.ollama_base_url,
        model=settings.ollama_model,
    )
    ollama_ok, ollama_detail = ollama.healthcheck()

    kokoro = KokoroONNXProvider(
        model_path=settings.kokoro_model_path,
        voices_path=settings.kokoro_voices_path,
    )
    kokoro_ok, kokoro_detail = kokoro.healthcheck()

    deps = {
        "postgres": _check_postgres(),
        "redis": _check_redis(settings.redis_url),
        "ollama": DependencyStatus(ok=ollama_ok, detail=ollama_detail),
        "kokoro": DependencyStatus(ok=kokoro_ok, detail=kokoro_detail),
        "ffmpeg": _check_ffmpeg(),
    }

    overall = "ready" if all(d.ok for d in deps.values()) else "degraded"
    return ReadinessResponse(status=overall, dependencies=deps)
