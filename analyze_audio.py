"""Analyze every audio file in `BFL Audio File/` with faster-whisper.

Outputs `audio_analysis.csv` with columns:
    - File Name
    - Languages         (comma-separated; one audio may have several)
    - Duration          (HH:MM:SS or MM:SS)

Multi-language detection works by slicing each audio into ~30s chunks and
running Whisper's language detector on each chunk independently, then
collecting every language that crosses a confidence threshold.
"""

from __future__ import annotations

import csv
import sys
import time
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel
from faster_whisper.audio import decode_audio

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
AUDIO_DIR = Path(__file__).parent / "BFL Audio File"
OUTPUT_CSV = Path(__file__).parent / "audio_analysis.csv"

# Whisper model size. Trade-off: speed vs accuracy.
#   tiny   ~75MB    fastest, lowest accuracy
#   base   ~150MB   fast, decent
#   small  ~500MB   balanced (recommended for language ID)
#   medium ~1.5GB   slower, accurate
#   large-v3 ~3GB   slowest, best
MODEL_SIZE = "small"

# Hardware
DEVICE = "cpu"           # change to "cuda" if you have a GPU + CUDA build
COMPUTE_TYPE = "int8"    # int8 for cpu, float16 for cuda

# Language-detection knobs
CHUNK_SECONDS = 30           # Whisper's native context window
SAMPLE_RATE = 16000          # what decode_audio returns
MIN_CHUNK_SECONDS = 2        # skip trailing chunks shorter than this
LANG_CONF_THRESHOLD = 0.45   # only count a language if it scores at least this

AUDIO_EXTS = {
    # pure audio
    ".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus", ".aac", ".wma",
    # video containers - ffmpeg/PyAV will pull the audio track out
    ".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def format_duration(seconds: float) -> str:
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def detect_languages(model: WhisperModel, audio: np.ndarray) -> list[str]:
    """Return every language detected across 30s chunks of the audio."""
    chunk_samples = CHUNK_SECONDS * SAMPLE_RATE
    min_samples = MIN_CHUNK_SECONDS * SAMPLE_RATE

    found: dict[str, float] = {}
    for start in range(0, len(audio), chunk_samples):
        chunk = audio[start : start + chunk_samples]
        if len(chunk) < min_samples:
            continue
        try:
            lang, prob, _all_probs = model.detect_language(audio=chunk)
        except Exception as exc:  # noqa: BLE001
            print(
                f"    ! language detection failed at {start // SAMPLE_RATE}s: {exc}",
                file=sys.stderr,
            )
            continue
        if prob >= LANG_CONF_THRESHOLD:
            # Keep the highest confidence seen for each language.
            found[lang] = max(found.get(lang, 0.0), prob)

    if not found:
        # Fallback: take whatever the full-file detector says.
        try:
            lang, _prob, _ = model.detect_language(audio=audio)
            return [lang]
        except Exception:  # noqa: BLE001
            return ["unknown"]

    # Sort by confidence (most confident first).
    return [lang for lang, _ in sorted(found.items(), key=lambda kv: -kv[1])]


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    if not AUDIO_DIR.is_dir():
        sys.exit(f"Folder not found: {AUDIO_DIR}")

    audio_files = sorted(
        p for p in AUDIO_DIR.iterdir() if p.suffix.lower() in AUDIO_EXTS
    )
    if not audio_files:
        sys.exit(f"No audio files found in {AUDIO_DIR}")

    print(f"Found {len(audio_files)} audio file(s) in {AUDIO_DIR.name}")
    print(f"Loading faster-whisper model: '{MODEL_SIZE}' ({DEVICE}/{COMPUTE_TYPE})...")
    t0 = time.time()
    model = WhisperModel(MODEL_SIZE, device=DEVICE, compute_type=COMPUTE_TYPE)
    print(f"Model ready in {time.time() - t0:.1f}s\n")

    rows: list[dict[str, str]] = []
    total_start = time.time()

    for idx, path in enumerate(audio_files, 1):
        print(f"[{idx:>3}/{len(audio_files)}] {path.name}")
        try:
            audio = decode_audio(str(path), sampling_rate=SAMPLE_RATE)
            duration_s = len(audio) / SAMPLE_RATE
            languages = detect_languages(model, audio)
            row = {
                "File Name": path.name,
                "Languages": ", ".join(languages),
                "Duration": format_duration(duration_s),
            }
            print(f"        duration={row['Duration']}  languages={row['Languages']}")
        except Exception as exc:  # noqa: BLE001
            print(f"        ! ERROR: {exc}", file=sys.stderr)
            row = {
                "File Name": path.name,
                "Languages": "ERROR",
                "Duration": "",
            }
        rows.append(row)

    with OUTPUT_CSV.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["File Name", "Languages", "Duration"])
        writer.writeheader()
        writer.writerows(rows)

    elapsed = time.time() - total_start
    print(
        f"\nDone in {elapsed / 60:.1f} min. "
        f"CSV written to: {OUTPUT_CSV}"
    )


if __name__ == "__main__":
    main()
