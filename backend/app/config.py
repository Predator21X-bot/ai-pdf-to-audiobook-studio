from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_ROOT = Path("/data") if Path("/data").exists() else (REPO_ROOT / "data")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", str(REPO_ROOT / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AI PDF-to-Audiobook Studio"
    environment: str = "development"
    api_prefix: str = "/api"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # Database & Broker
    database_url: str = "postgresql+psycopg://audiobook:audiobook@localhost:5432/audiobook"
    redis_url: str = "redis://localhost:6379/0"

    # Pluggable Provider Selection
    llm_provider: str = "ollama"
    tts_provider: str = "kokoro"
    ocr_provider: str = "none"
    storage_backend: str = "local"

    # Local Storage Paths (auto-detects /data inside Docker vs ./data locally)
    data_dir: Path = DEFAULT_DATA_ROOT / "books"
    models_dir: Path = DEFAULT_DATA_ROOT / "models"

    # Ollama (runs natively on macOS host for Apple Silicon Metal acceleration)
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    ollama_timeout_seconds: float = 120.0

    # Kokoro-82M (kokoro-onnx)
    kokoro_model_path: Path = DEFAULT_DATA_ROOT / "models" / "kokoro-v1.0.onnx"
    kokoro_voices_path: Path = DEFAULT_DATA_ROOT / "models" / "voices-v1.0.bin"
    kokoro_default_voice: str = "af_heart"


@lru_cache
def get_settings() -> Settings:
    return Settings()
