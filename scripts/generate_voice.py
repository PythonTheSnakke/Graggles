#!/usr/bin/env python3
"""Local CPU text-to-speech with Kokoro-82M at viral pace: tight trims, micro-gaps, auto outro."""
from __future__ import annotations

import json
import os
import re
import traceback

import numpy as np
import soundfile as sf

from common import (
    AUDIO_DIR, CHARACTERS, MAX_SECONDS, NARRATOR_VOICE, OUTPUT_DIR,
    SAMPLE_RATE, SCRIPT_PATH, TIMING_PATH, VOICEOVER_PATH, fail, load_json,
)

SPEED = float(os.environ.get("VOICE_SPEED", "1.22"))
SILENCE_THRESHOLD = 0.005   # amplitude below this is treated as silence when trimming
MICRO_GAP = 0.08            # between sentences and between dialogue lines
SCENE_GAP = 0.20            # between scene cuts
OUTRO_TAIL = 0.15           # breathing room after the outro hook
MIN_TOTAL = 61.5            # final audio must be at least this long (strictly over 60s)
EXPECTED_RANGE = (64.0, 85.0)

OUTROS = {
    "kurzgesagt": [
        "Follow for more mind-bending science.",
        "Hit follow, tomorrow's fact is even stranger.",
        "Follow along, you'll never see it the same way.",
    ],
    "lowpoly3d": [
        "Follow for part two. It gets so much worse.",
        "Follow, because you won't believe what happens next.",
        "Stay tuned, this story isn't over yet.",
    ],
}


def load_pipeline():
    try:
        from kokoro import KPipeline
    except ImportError as exc:
        fail(f"The 'kokoro' package is not installed: {exc}. Run: pip install -r requirements.txt")
    try:
        return KPipeline(lang_code="a", repo_id="hexgrad/Kokoro-82M")
    except Exception as exc:  # noqa: BLE001
        fail(f"Could not initialise Kokoro (is espeak-ng installed and the network reachable?): {exc}")


def silence(seconds: float) -> np.ndarray:
    return np.zeros(int(round(seconds * SAMPLE_RATE)), dtype=np.float32)


def trim_silence(audio: np.ndarray, threshold: float = SILENCE_THRESHOLD) -> np.ndarray:
    """Cut leading/trailing samples whose amplitude is below the threshold, then de-click the edges."""
    idx = np.flatnonzero(np.abs(audio) >= threshold)
    if idx.size == 0:
        raise RuntimeError("Kokoro returned a silent clip.")
    out = audio[idx[0]: idx[-1] + 1].copy()
    fade = min(int(0.003 * SAMPLE_RATE), len(out) // 2)
    if fade > 0:
        ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
        out[:fade] *= ramp
        out[-fade:] *= ramp[::-1]
    return out


def split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"(?<=[.!?\u2026])\s+", text.strip()) if p.strip()]
    merged: list[str] = []
    carry = ""
    for part in parts:
        cur = f"{carry} {part}".strip() if carry else part
        if len(cur.split()) < 3:
            carry = cur
            continue
        merged.append(cur)
        carry = ""
    if carry:
        if merged:
            merged[-1] = f"{merged[-1]} {carry}"
        else:
            merged.append(carry)
    return merged


def synth_sentence(pipeline, text: str, voice: str) -> np.ndarray:
    chunks = []
    for _, _, audio in pipeline(text, voice=voice, speed=SPEED):
        if audio is None:
            continue
        arr = audio.detach().cpu().numpy() if hasattr(audio, "detach") else np.asarray(audio)
        chunks.append(arr.astype(np.float32).reshape(-1))
    if not chunks:
        raise RuntimeError(f"Kokoro returned no audio for: {text[:60]!r}")
    return trim_silence(np.concatenate(chunks))


def synth_line(pipeline, text: str, voice: str) -> np.ndarray:
    """One spoken line = trimmed sentences joined by a 0.08s micro-gap."""
    pieces: list[np.ndarray] = []
    for k, sentence in enumerate(split_sentences(text)):
        if k:
            pieces.append(silence(MICRO_GAP))
        pieces.append(synth_sentence(pipeline, sentence, voice))
    if not pieces:
        raise RuntimeError(f"No speakable text in: {text[:60]!r}")
    return np.concatenate(pieces)


def segments_for(scene: dict, style: str):
    if style == "lowpoly3d":
        for line in scene["lines"]:
            yield line["speaker"], line["text"], CHARACTERS[line["speaker"]]["voice"]
    else:
        yield "Narrator", scene["narration"], NARRATOR_VOICE


def build(pipeline, script: dict, style: str):
    scene_audio, scene_meta = [], []
    cursor = 0  # samples
    n_scenes = len(script["scenes"])
    for idx, scene in enumerate(script["scenes"]):
        segs = list(segments_for(scene, style))
        parts, lines = [], []
        scene_start = cursor
        for k, (speaker, text, voice) in enumerate(segs):
            audio = synth_line(pipeline, text, voice)
            lines.append({
                "speaker": speaker, "text": text, "voice": voice,
                "start": cursor / SAMPLE_RATE, "end": (cursor + len(audio)) / SAMPLE_RATE,
            })
            parts.append(audio)
            cursor += len(audio)
            gap = silence(MICRO_GAP if k < len(segs) - 1 else SCENE_GAP)
            parts.append(gap)
            cursor += len(gap)
        scene_audio.append(np.concatenate(parts))
        scene_meta.append({
            "index": idx, "id": scene.get("scene", idx + 1),
            "start": scene_start / SAMPLE_RATE, "end": cursor / SAMPLE_RATE,
            "duration": (cursor - scene_start) / SAMPLE_RATE, "lines": lines,
        })
        print(f"[voice] scene {idx + 1}/{n_scenes}: {scene_meta[-1]['duration']:.1f}s", flush=True)
    return scene_audio, scene_meta


def add_outro_if_needed(pipeline, script: dict, style: str, scene_audio: list, scene_meta: list) -> bool:
    """If total audio < 61.5s, append a short outro hook (2-3s) to the last scene."""
    cursor = sum(len(a) for a in scene_audio)
    if cursor / SAMPLE_RATE >= MIN_TOTAL:
        return False

    last = scene_meta[-1]
    if style == "lowpoly3d":
        speaker = last["lines"][-1]["speaker"]
        voice = CHARACTERS[speaker]["voice"]
    else:
        speaker, voice = "Narrator", NARRATOR_VOICE

    pool = OUTROS[style]
    first = sum(ord(c) for c in script.get("title", "")) % len(pool)
    extra: list[np.ndarray] = []
    for n in range(3):
        if cursor / SAMPLE_RATE >= MIN_TOTAL - OUTRO_TAIL:
            break
        text = pool[(first + n) % len(pool)]
        audio = synth_line(pipeline, text, voice)
        last["lines"].append({
            "speaker": speaker, "text": text, "voice": voice, "outro": True,
            "start": cursor / SAMPLE_RATE, "end": (cursor + len(audio)) / SAMPLE_RATE,
        })
        extra.append(audio)
        cursor += len(audio)
        gap = silence(MICRO_GAP)
        extra.append(gap)
        cursor += len(gap)

    tail = silence(OUTRO_TAIL)
    extra.append(tail)
    cursor += len(tail)

    if cursor / SAMPLE_RATE < MIN_TOTAL:  # last resort: extend the final pause
        pad = silence(MIN_TOTAL - cursor / SAMPLE_RATE + 0.1)
        extra.append(pad)
        cursor += len(pad)

    scene_audio[-1] = np.concatenate([scene_audio[-1], *extra])
    last["end"] = cursor / SAMPLE_RATE
    last["duration"] = last["end"] - last["start"]
    print(f"[voice] added outro hook; total now {cursor / SAMPLE_RATE:.1f}s", flush=True)
    return True


def main() -> None:
    script = load_json(SCRIPT_PATH)
    style = script.get("style")
    if style not in ("kurzgesagt", "lowpoly3d"):
        fail("script.json has no valid 'style'. Re-run scripts/generate_script.py.")
    if not script.get("scenes"):
        fail("script.json contains no scenes.")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    pipeline = load_pipeline()

    print(f"[voice] Kokoro speed={SPEED}", flush=True)
    try:
        scene_audio, scene_meta = build(pipeline, script, style)
        outro_added = add_outro_if_needed(pipeline, script, style, scene_audio, scene_meta)
    except RuntimeError as exc:
        fail(str(exc))

    full = np.concatenate(scene_audio)
    total = len(full) / SAMPLE_RATE
    print(f"[voice] total duration {total:.2f}s", flush=True)

    if total <= 60.0:
        fail(f"Voiceover is {total:.1f}s; it must be strictly over 60s.")
    if total > MAX_SECONDS:
        fail(
            f"Voiceover is {total:.1f}s, above the 150s limit. "
            "Re-run generate_script.py to get a script with a lower word count."
        )
    if not EXPECTED_RANGE[0] <= total <= EXPECTED_RANGE[1]:
        print(f"[voice] note: {total:.1f}s is outside the usual {EXPECTED_RANGE[0]:.0f}-{EXPECTED_RANGE[1]:.0f}s target but within limits.", flush=True)

    peak = float(np.max(np.abs(full))) if full.size else 0.0
    gain = 0.92 / peak if peak > 0 else 1.0

    for meta, audio in zip(scene_meta, scene_audio):
        path = AUDIO_DIR / f"scene_{meta['index'] + 1:02d}.wav"
        sf.write(str(path), audio * gain, SAMPLE_RATE, subtype="PCM_16")
        meta["audio"] = str(path.relative_to(OUTPUT_DIR.parent))
    sf.write(str(VOICEOVER_PATH), full * gain, SAMPLE_RATE, subtype="PCM_16")

    timing = {
        "style": style, "sample_rate": SAMPLE_RATE, "speed": SPEED,
        "outro_added": outro_added, "total_duration": total, "scenes": scene_meta,
    }
    TIMING_PATH.write_text(json.dumps(timing, indent=2), encoding="utf-8")
    print(f"[voice] wrote {VOICEOVER_PATH} ({total:.1f}s) and {TIMING_PATH}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        fail("Interrupted.", 130)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        fail(f"Unexpected error: {exc}")
