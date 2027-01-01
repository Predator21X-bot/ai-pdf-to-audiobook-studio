from abc import ABC, abstractmethod
from pathlib import Path


class StorageBackend(ABC):
    """Abstract storage interface supporting Local Filesystem (v1) and S3/MinIO (v2)."""

    @abstractmethod
    def save_bytes(self, relative_path: str, data: bytes) -> str:
        raise NotImplementedError

    @abstractmethod
    def resolve_path(self, relative_path: str) -> Path:
        raise NotImplementedError

    @abstractmethod
    def exists(self, relative_path: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    def delete(self, relative_path: str) -> None:
        raise NotImplementedError
