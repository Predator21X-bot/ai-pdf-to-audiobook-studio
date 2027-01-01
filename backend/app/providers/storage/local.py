from pathlib import Path

from app.providers.storage.base import StorageBackend


class LocalStorageBackend(StorageBackend):
    """Local filesystem storage under a configured root directory."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir.resolve()

    def resolve_path(self, relative_path: str) -> Path:
        candidate = (self.root_dir / relative_path).resolve()
        if not candidate.is_relative_to(self.root_dir):
            raise ValueError(f"Path escapes storage root: {relative_path}")
        return candidate

    def save_bytes(self, relative_path: str, data: bytes) -> str:
        target = self.resolve_path(relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return relative_path

    def exists(self, relative_path: str) -> bool:
        return self.resolve_path(relative_path).exists()

    def delete(self, relative_path: str) -> None:
        target = self.resolve_path(relative_path)
        if target.exists():
            target.unlink()
