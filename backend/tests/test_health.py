from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.providers.storage.local import LocalStorageBackend

client = TestClient(app)


def test_liveness_endpoint() -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "AI PDF-to-Audiobook Studio"


def test_readiness_endpoint_returns_dependency_map() -> None:
    response = client.get("/api/health/readiness")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] in {"ready", "degraded"}
    assert set(body["dependencies"].keys()) == {"postgres", "redis", "ollama", "kokoro", "ffmpeg"}


def test_local_storage_blocks_path_traversal(tmp_path: Path) -> None:
    storage = LocalStorageBackend(tmp_path)
    saved = storage.save_bytes("book-1/source.pdf", b"%PDF-1.4")
    assert storage.exists(saved)

    try:
        storage.resolve_path("../../etc/passwd")
        assert False, "Expected ValueError on path traversal"
    except ValueError:
        pass
