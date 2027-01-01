from __future__ import annotations

import io
import shutil
import subprocess
import wave
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.pipeline.chunker import ChunkingConfig, chunk_chapter_for_tts
from app.providers.tts.base import SynthesizedAudio, TTSProvider

ChapterProgressCallback = Callable[[int, int], None]


@dataclass(frozen=True)
class ChapterAudioResult:
    output_path: Path
    duration_ms: int
    chunk_count: int
    mastered_with_ffmpeg: bool


def pcm_to_wav_bytes(pcm_bytes: bytes, sample_rate: int, channels: int = 1) -> bytes:
    """Wrap raw 16-bit signed little-endian PCM bytes in a standard RIFF WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)  # 16-bit PCM
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def make_silence_pcm(duration_ms: int, sample_rate: int, channels: int = 1) -> bytes:
    """Generate exact silent 16-bit PCM bytes for natural sentence/paragraph/chapter pauses."""
    if duration_ms <= 0:
        return b""
    num_frames = int((sample_rate * duration_ms) / 1000)
    return b"\x00" * (num_frames * channels * 2)


def read_wav_pcm(wav_path: Path) -> SynthesizedAudio:
    with wave.open(str(wav_path), "rb") as wf:
        sample_rate = wf.getframerate()
        pcm_bytes = wf.readframes(wf.getnframes())
    return SynthesizedAudio(pcm_bytes=pcm_bytes, sample_rate=sample_rate)


def stitch_chunks_to_wav(
    segments: list[tuple[SynthesizedAudio, int]],
    output_wav_path: Path,
) -> int:
    """Stitch synthesized PCM segments with trailing silence padding into a single WAV file.

    Returns exact audio duration in milliseconds.
    """
    if not segments:
        raise ValueError("Cannot stitch empty segment list.")

    sample_rate = segments[0][0].sample_rate
    output_wav_path.parent.mkdir(parents=True, exist_ok=True)

    total_bytes = 0
    with wave.open(str(output_wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)

        for idx, (audio, pause_ms) in enumerate(segments):
            if audio.sample_rate != sample_rate:
                raise ValueError(
                    f"Sample rate mismatch: expected {sample_rate}, got {audio.sample_rate}"
                )
            wf.writeframes(audio.pcm_bytes)
            total_bytes += len(audio.pcm_bytes)

            if pause_ms > 0 and idx < len(segments) - 1:
                silence = make_silence_pcm(pause_ms, sample_rate)
                wf.writeframes(silence)
                total_bytes += len(silence)

    total_frames = total_bytes // 2
    return round((total_frames / sample_rate) * 1000)


def probe_duration_ms(audio_path: Path) -> int:
    """Determine exact duration in milliseconds using ffprobe, with stdlib WAV fallback."""
    if audio_path.suffix.lower() == ".wav":
        with wave.open(str(audio_path), "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate()
            return round((frames / rate) * 1000) if rate > 0 else 0

    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return 0

    res = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    seconds = float(res.stdout.strip())
    return round(seconds * 1000)


def master_chapter_with_ffmpeg(
    input_wav_path: Path,
    output_m4a_path: Path,
    target_lufs: float = -18.0,
    true_peak: float = -1.5,
    bitrate: str = "96k",
) -> int:
    """Apply EBU R128 loudness normalization and encode streamable AAC M4A via FFmpeg."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FileNotFoundError("ffmpeg binary not found in PATH")

    output_m4a_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(input_wav_path),
        "-af",
        f"loudnorm=I={target_lufs}:TP={true_peak}:LRA=11",
        "-c:a",
        "aac",
        "-b:a",
        bitrate,
        "-ar",
        "44100",
        "-ac",
        "1",
        "-movflags",
        "+faststart",
        str(output_m4a_path),
    ]
    subprocess.run(cmd, capture_output=True, text=True, check=True)
    return probe_duration_ms(output_m4a_path)


def synthesize_chapter_audio(
    chapter_title: str,
    cleaned_text: str,
    tts_provider: TTSProvider,
    voice_id: str,
    speed: float,
    output_path: Path,
    checkpoint_dir: Path | None = None,
    chunking_config: ChunkingConfig | None = None,
    progress_cb: ChapterProgressCallback | None = None,
) -> ChapterAudioResult:
    """Synthesize a full chapter with chunk-level checkpointing and FFmpeg EBU R128 mastering."""
    chunks = chunk_chapter_for_tts(chapter_title, cleaned_text, config=chunking_config)
    if not chunks:
        raise ValueError("Chapter has no text to synthesize.")

    if checkpoint_dir is not None:
        checkpoint_dir.mkdir(parents=True, exist_ok=True)

    segments: list[tuple[SynthesizedAudio, int]] = []
    total = len(chunks)

    for chunk in chunks:
        chunk_file = checkpoint_dir / f"chunk_{chunk.index:05d}.wav" if checkpoint_dir else None
        if chunk_file is not None and chunk_file.exists():
            audio = read_wav_pcm(chunk_file)
        else:
            audio = tts_provider.synthesize(chunk.text, voice_id=voice_id, speed=speed)
            if chunk_file is not None:
                chunk_file.write_bytes(pcm_to_wav_bytes(audio.pcm_bytes, audio.sample_rate))

        segments.append((audio, chunk.pause_after_ms))
        if progress_cb is not None:
            progress_cb(chunk.index + 1, total)

    stitched_wav = output_path.with_suffix(".raw.wav")
    wav_duration_ms = stitch_chunks_to_wav(segments, stitched_wav)

    if shutil.which("ffmpeg") and output_path.suffix.lower() != ".wav":
        duration_ms = master_chapter_with_ffmpeg(stitched_wav, output_path)
        stitched_wav.unlink(missing_ok=True)
        return ChapterAudioResult(
            output_path=output_path,
            duration_ms=duration_ms,
            chunk_count=total,
            mastered_with_ffmpeg=True,
        )

    # Graceful fallback when FFmpeg is unavailable (e.g. non-Docker local laptop testing)
    final_wav = output_path.with_suffix(".wav")
    stitched_wav.replace(final_wav)
    return ChapterAudioResult(
        output_path=final_wav,
        duration_ms=wav_duration_ms,
        chunk_count=total,
        mastered_with_ffmpeg=False,
    )
