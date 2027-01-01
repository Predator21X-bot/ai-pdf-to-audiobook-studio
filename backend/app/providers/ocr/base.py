from abc import ABC, abstractmethod


class OCRProvider(ABC):
    """Pluggable OCR seam for image-only or garbled pages detected by the Quality Gate."""

    @abstractmethod
    def extract_text_from_image(self, image_bytes: bytes) -> str:
        raise NotImplementedError
