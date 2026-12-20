"""Shared constants and helpers for the automated Shorts pipeline."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "output"
AUDIO_DIR = OUTPUT_DIR / "audio"
DATA_DIR = ROOT / "data"
SCRIPT_PATH = OUTPUT_DIR / "script.json"
TIMING_PATH = OUTPUT_DIR / "timing.json"
VOICEOVER_PATH = OUTPUT_DIR / "voiceover.wav"

WIDTH, HEIGHT = 1080, 1920
MIN_SECONDS, MAX_SECONDS = 60.0, 90.0
SAMPLE_RATE = 24000
STYLES = ("kurzgesagt", "lowpoly3d")
NARRATOR_VOICE = os.environ.get("NARRATOR_VOICE", "af_heart")

# Recurring low-poly cast. Voices are Kokoro-82M American-English presets.
CHARACTERS = {
    "Max": {
        "voice": "am_michael",
        "role": "anxious overthinker and the main point-of-view character",
        "skin": "#f1c27d", "shirt": "#3b82f6", "pants": "#1f2937",
        "hair": "#3b2314", "hair_style": "short",
    },
    "Luna": {
        "voice": "af_bella",
        "role": "sharp, sarcastic best friend who sees through everything",
        "skin": "#e0ac84", "shirt": "#ec4899", "pants": "#4c1d95",
        "hair": "#111827", "hair_style": "long",
    },
    "Gus": {
        "voice": "am_fenrir",
        "role": "chaotic, overconfident friend who starts all the trouble",
        "skin": "#8d5524", "shirt": "#22c55e", "pants": "#78350f",
        "hair": "#f59e0b", "hair_style": "cap",
    },
}

KURZ_ICONS = [
    "atom", "planet", "star", "drop", "brain", "clock", "bulb",
    "rocket", "gear", "wave", "earth", "cell", "question",
]
MOTIONS = ["zoom_in", "zoom_out", "pan_left", "pan_right", "pan_up"]
PALETTES = {
    "deep_space": {"bg1": "#0b1030", "bg2": "#2d1b69", "a1": "#ff5d8f", "a2": "#43d9ff", "a3": "#ffd23f", "light": "#f4f1ff"},
    "sunset": {"bg1": "#2b1055", "bg2": "#e4577a", "a1": "#ffd166", "a2": "#06d6a0", "a3": "#4cc9f0", "light": "#fff4e6"},
    "ocean": {"bg1": "#03045e", "bg2": "#0077b6", "a1": "#48cae4", "a2": "#ffd166", "a3": "#ff6b9d", "light": "#effcff"},
    "forest": {"bg1": "#0b3d2e", "bg2": "#1b7f5c", "a1": "#9be564", "a2": "#ffd166", "a3": "#ff7b54", "light": "#f0fff4"},
    "magma": {"bg1": "#2a0a12", "bg2": "#a4161a", "a1": "#ff9f1c", "a2": "#ffd60a", "a3": "#ff5d8f", "light": "#fff1e6"},
    "neon": {"bg1": "#10002b", "bg2": "#3c096c", "a1": "#00f5d4", "a2": "#f15bb5", "a3": "#fee440", "light": "#f8f0ff"},
}
SETTINGS = ["bedroom", "office", "street", "cafe", "school"]
CAMERAS = ["wide", "medium", "close"]


def fail(message: str, code: int = 1) -> None:
    print(f"ERROR: {message}", file=sys.stderr, flush=True)
    sys.exit(code)


def get_style() -> str:
    style = os.environ.get("VIDEO_STYLE", "kurzgesagt").strip().lower()
    if style not in STYLES:
        fail(f"VIDEO_STYLE must be one of {STYLES}, got '{style}'.")
    return style


def load_json(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        fail(f"Missing file: {path}. Run the previous pipeline step first.")
    except json.JSONDecodeError as exc:
        fail(f"Invalid JSON in {path}: {exc}")
    return {}


def word_count(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9]+(?:['\u2019\-][A-Za-z0-9]+)*", text))


def require_binary(name: str) -> str:
    from shutil import which
    found = which(name)
    if not found:
        fail(f"Required executable '{name}' was not found on PATH.")
    return found


def run(cmd: list, what: str) -> None:
    cmd = [str(c) for c in cmd]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True)
    except FileNotFoundError:
        fail(f"{what}: executable not found: {cmd[0]}")
    except subprocess.CalledProcessError as exc:
        tail = (exc.stderr or exc.stdout or "")[-2500:]
        fail(f"{what} failed (exit {exc.returncode}):\n{tail}")


def probe_duration(path: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True,
    )
    try:
        return float(result.stdout.strip())
    except ValueError:
        fail(f"ffprobe could not read the duration of {path}: {result.stderr.strip()}")
    return 0.0


def mux_clips(clips: list, audio: Path, out: Path) -> None:
    """Concatenate identically-encoded scene clips and lay the voiceover underneath."""
    list_path = Path(out).with_suffix(".txt")
    list_path.write_text(
        "".join(f"file '{Path(c).resolve().as_posix()}'\n" for c in clips), encoding="utf-8"
    )
    run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
         "-i", list_path, "-i", audio, "-map", "0:v:0", "-map", "1:a:0",
         "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
         "-shortest", "-movflags", "+faststart", out],
        "final mux",
    )
    list_path.unlink(missing_ok=True)
    duration = probe_duration(out)
    print(f"Final video: {out} ({duration:.1f}s)", flush=True)
    if not (MIN_SECONDS - 1.0 <= duration <= MAX_SECONDS + 1.0):
        fail(f"Final video duration {duration:.1f}s is outside the 60-90s window.")
