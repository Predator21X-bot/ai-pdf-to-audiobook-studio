#!/usr/bin/env python3
"""Download Kokoro-82M ONNX weights (~337 MB total) into ./data/models/."""

from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

BASE_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
FILES = [
    ("kokoro-v1.0.onnx", f"{BASE_URL}/kokoro-v1.0.onnx", "~310 MB"),
    ("voices-v1.0.bin", f"{BASE_URL}/voices-v1.0.bin", "~27 MB"),
]


def _progress(block_num: int, block_size: int, total_size: int) -> None:
    if total_size <= 0:
        return
    downloaded = min(block_num * block_size, total_size)
    pct = (downloaded / total_size) * 100
    mb_done = downloaded / (1024 * 1024)
    mb_total = total_size / (1024 * 1024)
    sys.stdout.write(f"\r  {pct:5.1f}% ({mb_done:.1f} / {mb_total:.1f} MB)")
    sys.stdout.flush()


def main() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    models_dir = repo_root / "data" / "models"
    models_dir.mkdir(parents=True, exist_ok=True)

    print(f"Target directory: {models_dir}")
    for filename, url, approx_size in FILES:
        dest = models_dir / filename
        if dest.exists() and dest.stat().st_size > 0:
            size_mb = dest.stat().st_size / (1024 * 1024)
            print(f"[skip] {filename} already exists ({size_mb:.1f} MB)")
            continue

        tmp_dest = dest.with_suffix(dest.suffix + ".part")
        print(f"[download] {filename} ({approx_size}) from {url}")
        try:
            urllib.request.urlretrieve(url, tmp_dest, reporthook=_progress)
            sys.stdout.write("\n")
            tmp_dest.replace(dest)
            print(f"[ok] Saved {dest}")
        except Exception as exc:
            tmp_dest.unlink(missing_ok=True)
            print(f"\n[error] Failed to download {filename}: {exc}", file=sys.stderr)
            sys.exit(1)

    print("\nKokoro-82M weights ready! Refresh System Readiness at http://localhost:5173.")


if __name__ == "__main__":
    main()
