from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ChapterExportItem:
    order_index: int
    title: str
    audio_path: Path
    duration_ms: int


def _escape_ffmetadata(value: str) -> str:
    """Escape special characters required by FFmpeg FFMETADATA1 syntax."""
    return (
        value.replace("\\", "\\\\")
        .replace("=", "\\=")
        .replace(";", "\\;")
        .replace("#", "\\#")
        .replace("\n", " ")
    )


def _safe_filename(name: str, max_len: int = 80) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._ -]+", "", name).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return (cleaned or "chapter")[:max_len]


def build_ffmetadata(
    book_title: str,
    author: str | None,
    narrator: str | None,
    chapters: list[ChapterExportItem],
) -> str:
    """Build FFmpeg FFMETADATA1 content with cumulative millisecond chapter markers."""
    lines = [
        ";FFMETADATA1",
        f"title={_escape_ffmetadata(book_title)}",
        f"album={_escape_ffmetadata(book_title)}",
        "genre=Audiobook",
    ]
    if author:
        lines.append(f"artist={_escape_ffmetadata(author)}")
        lines.append(f"album_artist={_escape_ffmetadata(author)}")
    if narrator:
        lines.append(f"composer={_escape_ffmetadata(narrator)}")

    cursor_ms = 0
    for ch in chapters:
        duration = max(1, ch.duration_ms)
        start_ms = cursor_ms
        end_ms = cursor_ms + duration
        lines.extend(
            [
                "",
                "[CHAPTER]",
                "TIMEBASE=1/1000",
                f"START={start_ms}",
                f"END={end_ms}",
                f"title={_escape_ffmetadata(ch.title)}",
            ]
        )
        cursor_ms = end_ms

    return "\n".join(lines) + "\n"


def export_m4b(
    book_title: str,
    author: str | None,
    narrator: str | None,
    chapters: list[ChapterExportItem],
    output_m4b_path: Path,
    cover_image_path: Path | None = None,
) -> Path:
    """Package mastered chapters into a single chapter-indexed M4B audiobook with cover art."""
    if not chapters:
        raise ValueError("No audio chapters available for M4B export.")

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FileNotFoundError(
            "FFmpeg is required for M4B export. Run via Docker Compose or install FFmpeg locally."
        )

    output_m4b_path.parent.mkdir(parents=True, exist_ok=True)
    metadata_text = build_ffmetadata(book_title, author, narrator, chapters)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        concat_file = tmp / "concat.txt"
        meta_file = tmp / "ffmetadata.txt"

        concat_lines = [
            f"file '{str(ch.audio_path.resolve()).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'"
            for ch in chapters
        ]
        concat_file.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")
        meta_file.write_text(metadata_text, encoding="utf-8")

        cmd = [
            ffmpeg,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_file),
            "-i",
            str(meta_file),
        ]

        has_cover = cover_image_path is not None and cover_image_path.exists()
        if has_cover:
            cmd.extend(["-i", str(cover_image_path)])

        cmd.extend(["-map", "0:a", "-map_metadata", "1"])
        if has_cover:
            cmd.extend(
                [
                    "-map",
                    "2:v",
                    "-c:v",
                    "mjpeg",
                    "-disposition:v:0",
                    "attached_pic",
                ]
            )

        cmd.extend(
            [
                "-c:a",
                "aac",
                "-b:a",
                "96k",
                "-movflags",
                "+faststart",
                str(output_m4b_path),
            ]
        )
        subprocess.run(cmd, capture_output=True, text=True, check=True)

    return output_m4b_path


def export_mp3_zip(
    book_title: str,
    author: str | None,
    chapters: list[ChapterExportItem],
    output_zip_path: Path,
) -> Path:
    """Package numbered, tagged chapter MP3s (or WAVs if FFmpeg unavailable) into a ZIP archive."""
    if not chapters:
        raise ValueError("No audio chapters available for ZIP export.")

    output_zip_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = shutil.which("ffmpeg")

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        with zipfile.ZipFile(output_zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for idx, ch in enumerate(chapters, start=1):
                prefix = f"{idx:02d} - {_safe_filename(ch.title)}"
                if ffmpeg:
                    mp3_path = tmp / f"{prefix}.mp3"
                    cmd = [
                        ffmpeg,
                        "-y",
                        "-i",
                        str(ch.audio_path),
                        "-c:a",
                        "libmp3lame",
                        "-b:a",
                        "128k",
                        "-metadata",
                        f"title={ch.title}",
                        "-metadata",
                        f"album={book_title}",
                        "-metadata",
                        f"track={idx}/{len(chapters)}",
                    ]
                    if author:
                        cmd.extend(["-metadata", f"artist={author}"])
                    cmd.append(str(mp3_path))
                    subprocess.run(cmd, capture_output=True, text=True, check=True)
                    zf.write(mp3_path, arcname=f"{prefix}.mp3")
                else:
                    ext = ch.audio_path.suffix or ".wav"
                    zf.write(ch.audio_path, arcname=f"{prefix}{ext}")

    return output_zip_path
