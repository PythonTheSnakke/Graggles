#!/usr/bin/env bash
# Phase 1 scaffold: script generation, Kokoro TTS, dual-style renderers.
set -euo pipefail

mkdir -p scripts output data .github/workflows

# ---------------------------------------------------------------- .gitignore
cat > .gitignore <<'__GITIGNORE__'
__pycache__/
*.pyc
.env
output/
!data/
node_modules/
__GITIGNORE__

# ---------------------------------------------------------- requirements.txt
cat > requirements.txt <<'__REQUIREMENTS__'
# Install CPU-only torch first (keeps the install small):
#   pip install torch --index-url https://download.pytorch.org/whl/cpu
requests>=2.31
numpy>=1.26
soundfile>=0.12
kokoro>=0.9.4
misaki[en]>=0.9.4
playwright>=1.44
__REQUIREMENTS__

# ------------------------------------------------------------ scripts/common.py
cat > scripts/common.py <<'__COMMON_PY__'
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
__COMMON_PY__

# ------------------------------------------------- scripts/generate_script.py
cat > scripts/generate_script.py <<'__GENERATE_SCRIPT_PY__'
#!/usr/bin/env python3
"""Generate a humanized, fast-paced short-form video script with the free Gemini API."""
from __future__ import annotations

import json
import os
import random
import re
import sys
import time
import traceback
from datetime import datetime, timezone

import requests

from common import (
    CAMERAS, CHARACTERS, DATA_DIR, KURZ_ICONS, MOTIONS, OUTPUT_DIR, PALETTES,
    SCRIPT_PATH, SETTINGS, fail, get_style, word_count,
)

API_ROOT = "https://generativelanguage.googleapis.com/v1beta/models"
MODEL_FALLBACKS = ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-flash-latest"]
MAX_ATTEMPTS = 5
# At Kokoro speed 1.22 this lands the audio between roughly 64 and 85 seconds.
HARD_MIN_WORDS, HARD_MAX_WORDS = 235, 275
TARGET_LOW, TARGET_HIGH = 245, 265

BANNED = [
    "delve", "delves", "delving", "tapestry", "testament", "realm", "unleash",
    "unlock the", "harness", "leverage", "game-changer", "game changer",
    "ever-evolving", "embark", "beacon", "multifaceted", "myriad", "plethora",
    "moreover", "furthermore", "in conclusion", "dive into", "deep dive",
    "buckle up", "fascinating world", "let's explore", "in today's world",
    "it's important to note", "navigate the", "elevate", "intricate",
]
BANNED_RE = re.compile(
    r"(?<![A-Za-z])(" + "|".join(re.escape(w) for w in BANNED) + r")(?![A-Za-z])", re.IGNORECASE
)

KURZ_HINTS = [
    "space and astronomy", "the human body", "numbers and math paradoxes", "animal biology",
    "the ocean", "time and clocks", "everyday physics", "kitchen chemistry", "the brain and memory",
    "weather and earth science", "origins of everyday technology", "probability and luck",
    "microscopic life", "energy and electricity", "light and color",
]
LOWPOLY_HINTS = [
    "a group chat disaster", "a dumb bet that escalates", "a misunderstanding at a cafe",
    "the first day at a new school", "a prank that backfires", "a mystery of a missing item",
    "an awkward date arranged by friends", "a roommate rule gone wrong", "a secret that spreads",
    "a last-minute group project panic", "a fake rumor that gets out of hand",
]

SYSTEM = (
    "You are a veteran scriptwriter for viral vertical short videos. You write exactly the way "
    "real people talk out loud, fast and punchy. You output only valid JSON matching the requested "
    "schema. No markdown fences, no commentary."
)

HUMAN_RULES = f"""HUMAN CADENCE AND VIRAL PACING (critical, this is read aloud by a text-to-speech voice at fast speed):
- Sound like a smart friend telling you something over coffee, not like an article. Keep the energy up from the first word.
- No warm-up, no filler, no throat-clearing. Every sentence either hooks, escalates, or pays off.
- Vary sentence length hard. Mix a four-word punch with a longer winding sentence. Fragments are fine.
- Use contractions everywhere (it's, don't, you'd, here's). Start some sentences with "And", "But", or "So".
- Use rhetorical hooks and natural pauses: short questions, commas, dashes, and the occasional ellipsis.
- End most sentences cleanly with a period, question mark, or exclamation mark so the voice can breathe between them.
- Never use these words or phrases: {", ".join(sorted(set(BANNED)))}.
- Never say "in this video", "today we're going to", or "let's dive in". No greetings, no sign-offs like "like and subscribe".
- Write numbers and symbols as they are spoken ("three million", "about forty percent"). No digits, no abbreviations, no parentheses, no emojis, no hashtags, no stage directions in the spoken text.
- Each spoken sentence must be easy to say in one breath."""


def kurz_prompt(topic_line: str, avoid: list[str]) -> str:
    example = {
        "topic": "short topic label",
        "title": "Curiosity-driven title under 80 characters",
        "description": "Two punchy sentences for the post description.",
        "hashtags": ["#science", "#facts", "#learnontiktok", "#shorts", "#curiosity"],
        "scenes": [
            {
                "scene": 1,
                "narration": "Spoken narration for this scene.",
                "headline": "ONE TO FOUR WORDS",
                "icon": "atom",
                "secondary_icons": ["star"],
                "palette": "deep_space",
                "motion": "zoom_in",
            }
        ],
    }
    return f"""Write a fast-paced educational short-video script for a flat-vector animated explainer channel.

TOPIC: {topic_line}
Already covered recently (do NOT repeat): {json.dumps(avoid[-40:])}

STRUCTURE
- Exactly 6 or 7 scenes.
- Scene 1 is a hook of fewer than 14 words: a surprising claim, a weird question, or a "wait, what?" fact.
- Middle scenes each build the idea with one concrete image, number, or comparison. Aim for 32 to 45 words per scene.
- The last scene lands a punchy payoff and loops back to the hook so the video feels replayable.
- TOTAL narration across all scenes must be {TARGET_LOW}-{TARGET_HIGH} words (hard limits {HARD_MIN_WORDS}-{HARD_MAX_WORDS}). Count carefully. The voice reads at fast viral pace, so this word count produces about 64 to 85 seconds of audio.
- Every claim must be factually correct and specific.

{HUMAN_RULES}

VISUAL FIELDS (for the renderer)
- headline: 1 to 4 words, punchy on-screen label.
- icon: one of {KURZ_ICONS}
- secondary_icons: 0 to 2 items from the same icon list, different from icon.
- palette: one of {list(PALETTES)}
- motion: one of {MOTIONS}
- Vary icons, palettes, and motions across scenes.

Also return title (max 80 characters), description (max 300 characters), and 5 to 8 hashtags including #shorts.

Return ONLY JSON in exactly this shape:
{json.dumps(example, indent=2)}"""


def lowpoly_prompt(topic_line: str, avoid: list[str]) -> str:
    roster = "\n".join(f"- {n}: {c['role']}" for n, c in CHARACTERS.items())
    example = {
        "topic": "short story label",
        "title": "Hooky title under 80 characters",
        "description": "Two punchy sentences for the post description.",
        "hashtags": ["#storytime", "#funny", "#relatable", "#shorts", "#animation"],
        "characters": ["Max", "Luna"],
        "scenes": [
            {
                "scene": 1,
                "setting": "cafe",
                "camera": "medium",
                "visible_characters": ["Max", "Luna"],
                "lines": [
                    {"speaker": "Max", "text": "Line of dialogue."},
                    {"speaker": "Luna", "text": "Reply line."},
                ],
            }
        ],
    }
    return f"""Write a fast-paced, viral-style storytelling short as a conversation between recurring low-poly cartoon characters.

STORY SEED: {topic_line}
Already covered recently (do NOT repeat): {json.dumps(avoid[-40:])}

RECURRING CAST (pick 2 or 3; keep their personalities consistent):
{roster}

STRUCTURE
- Exactly 6 or 7 scenes. Scene 1 opens mid-drama with a hook line that makes people stay.
- Escalate: each scene raises the stakes or adds a twist. The final scene lands a funny or shocking payoff that makes people replay.
- Every scene has 2 to 5 lines of dialogue (about 32 to 45 spoken words per scene). Each line is assigned to exactly one speaker from the cast. Lines are 3 to 25 words.
- Characters talk to each other like real friends: interruptions, teasing, half-finished thoughts.
- TOTAL spoken words across ALL lines must be {TARGET_LOW}-{TARGET_HIGH} (hard limits {HARD_MIN_WORDS}-{HARD_MAX_WORDS}). Count carefully. The voices read at fast viral pace, so this word count produces about 64 to 85 seconds of audio.
- Keep it brand-safe: no profanity, no slurs, no violence.

{HUMAN_RULES}

SCENE FIELDS
- setting: one of {SETTINGS}
- camera: one of {CAMERAS}
- visible_characters: every character on screen in that scene (1 to 3). All speakers in the scene MUST be listed. Everyone listed faces the camera.
- characters (top level): the 2 or 3 cast names used in the whole story.

Also return title (max 80 characters), description (max 300 characters), and 5 to 8 hashtags including #shorts.

Return ONLY JSON in exactly this shape:
{json.dumps(example, indent=2)}"""


def clean_text(value) -> str:
    text = re.sub(r"[\[\]\(\)\{\}\*#@_<>|~^]", "", str(value or ""))
    return re.sub(r"\s+", " ", text).strip()


def validate(data, style: str):
    """Return (clean_script_dict, errors)."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return None, ["The top-level JSON value must be an object."]

    title = clean_text(data.get("title"))[:100]
    description = clean_text(data.get("description"))[:1000]
    topic = clean_text(data.get("topic")) or title
    if not title:
        errors.append("Missing 'title'.")
    if not description:
        errors.append("Missing 'description'.")

    raw_tags = data.get("hashtags")
    tags: list[str] = []
    if isinstance(raw_tags, list):
        for tag in raw_tags:
            tag = "#" + re.sub(r"[^A-Za-z0-9_]", "", str(tag))
            if len(tag) > 1 and tag.lower() not in [t.lower() for t in tags]:
                tags.append(tag)
    if "#shorts" not in [t.lower() for t in tags]:
        tags.append("#shorts")
    tags = tags[:8]

    scenes_in = data.get("scenes")
    if not isinstance(scenes_in, list) or not 6 <= len(scenes_in) <= 7:
        got = len(scenes_in) if isinstance(scenes_in, list) else "none"
        errors.append(f"'scenes' must be a list of 6 or 7 items (got {got}).")
        return None, errors

    cast: list[str] = []
    if style == "lowpoly3d":
        for name in data.get("characters") or []:
            if name in CHARACTERS and name not in cast:
                cast.append(name)
        if not 2 <= len(cast) <= 3:
            errors.append(f"'characters' must list 2 or 3 names from {list(CHARACTERS)}.")

    scenes_out = []
    all_text: list[str] = []
    total_words = 0

    for i, sc in enumerate(scenes_in):
        if not isinstance(sc, dict):
            errors.append(f"Scene {i + 1} must be an object.")
            continue

        if style == "kurzgesagt":
            narration = clean_text(sc.get("narration"))
            if word_count(narration) < 8:
                errors.append(f"Scene {i + 1} narration is missing or too short.")
            headline = " ".join(clean_text(sc.get("headline")).split()[:4]) or "WATCH THIS"
            icon = sc.get("icon") if sc.get("icon") in KURZ_ICONS else KURZ_ICONS[(i * 3) % len(KURZ_ICONS)]
            secondary = [x for x in (sc.get("secondary_icons") or []) if x in KURZ_ICONS and x != icon][:2]
            palette_names = list(PALETTES)
            palette = sc.get("palette") if sc.get("palette") in PALETTES else palette_names[i % len(palette_names)]
            motion = sc.get("motion") if sc.get("motion") in MOTIONS else MOTIONS[i % len(MOTIONS)]
            total_words += word_count(narration)
            all_text.append(narration)
            scenes_out.append({
                "scene": i + 1, "narration": narration, "headline": headline, "icon": icon,
                "secondary_icons": secondary, "palette": palette, "motion": motion,
            })
        else:
            lines_in = sc.get("lines")
            if not isinstance(lines_in, list) or not 1 <= len(lines_in) <= 6:
                errors.append(f"Scene {i + 1} needs 1 to 6 dialogue lines.")
                continue
            lines = []
            for j, line in enumerate(lines_in):
                speaker = line.get("speaker") if isinstance(line, dict) else None
                text = clean_text(line.get("text")) if isinstance(line, dict) else ""
                if speaker not in CHARACTERS or (cast and speaker not in cast):
                    errors.append(f"Scene {i + 1} line {j + 1}: speaker must be one of {cast or list(CHARACTERS)}.")
                    continue
                if word_count(text) < 2:
                    errors.append(f"Scene {i + 1} line {j + 1}: text is missing or too short.")
                    continue
                lines.append({"speaker": speaker, "text": text})
                total_words += word_count(text)
                all_text.append(text)
            if not lines:
                continue
            visible: list[str] = []
            for name in sc.get("visible_characters") or []:
                if name in cast and name not in visible:
                    visible.append(name)
            for line in lines:
                if line["speaker"] not in visible:
                    visible.append(line["speaker"])
            if not 1 <= len(visible) <= 3:
                errors.append(f"Scene {i + 1} must show 1 to 3 visible characters.")
            setting = sc.get("setting") if sc.get("setting") in SETTINGS else SETTINGS[i % len(SETTINGS)]
            camera = sc.get("camera") if sc.get("camera") in CAMERAS else CAMERAS[(i + 1) % len(CAMERAS)]
            scenes_out.append({
                "scene": i + 1, "setting": setting, "camera": camera,
                "visible_characters": visible, "lines": lines,
                "narration": " ".join(l["text"] for l in lines),
            })

    if not HARD_MIN_WORDS <= total_words <= HARD_MAX_WORDS:
        direction = "Add" if total_words < HARD_MIN_WORDS else "Cut"
        errors.append(
            f"Total spoken words is {total_words}; it must be {TARGET_LOW}-{TARGET_HIGH} "
            f"(hard limits {HARD_MIN_WORDS}-{HARD_MAX_WORDS}). "
            f"{direction} words while keeping 6-7 scenes."
        )

    banned_hits = sorted({m.group(1).lower() for t in all_text for m in BANNED_RE.finditer(t)})
    if banned_hits:
        errors.append(f"Remove banned words/phrases: {banned_hits}.")

    if errors:
        return None, errors

    result = {
        "style": style,
        "topic": topic,
        "title": title,
        "description": description,
        "hashtags": tags,
        "total_words": total_words,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    if style == "lowpoly3d":
        result["characters"] = cast
    result["scenes"] = scenes_out
    return result, []


def extract_json(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))


def call_gemini(api_key: str, user_prompt: str, temperature: float) -> str:
    models = []
    env_model = os.environ.get("GEMINI_MODEL", "").strip()
    if env_model:
        models.append(env_model)
    models += [m for m in MODEL_FALLBACKS if m not in models]

    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {
            "temperature": temperature,
            "topP": 0.95,
            "maxOutputTokens": 8192,
            "responseMimeType": "application/json",
        },
    }
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
    last_error = "unknown error"

    for model in models:
        url = f"{API_ROOT}/{model}:generateContent"
        for attempt in range(4):
            try:
                resp = requests.post(url, headers=headers, json=body, timeout=120)
            except requests.RequestException as exc:
                last_error = f"{model}: network error {exc}"
                time.sleep(2 ** attempt)
                continue
            if resp.status_code == 200:
                try:
                    candidates = resp.json().get("candidates") or []
                    parts = candidates[0]["content"]["parts"]
                    text = "".join(p.get("text", "") for p in parts).strip()
                except (KeyError, IndexError, TypeError, ValueError):
                    last_error = f"{model}: empty or blocked response"
                    time.sleep(2)
                    continue
                if text:
                    return text
                last_error = f"{model}: empty text"
                continue
            if resp.status_code in (401, 403):
                fail(f"Gemini API rejected the key ({resp.status_code}): {resp.text[:300]}")
            if resp.status_code in (429, 500, 502, 503, 504):
                last_error = f"{model}: HTTP {resp.status_code}"
                time.sleep(min(60, 4 * 2 ** attempt))
                continue
            last_error = f"{model}: HTTP {resp.status_code} {resp.text[:300]}"
            break  # try the next model
    raise RuntimeError(f"Gemini request failed: {last_error}")


def load_used() -> list[dict]:
    path = DATA_DIR / "used_topics.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def save_used(entries: list[dict]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "used_topics.json").write_text(
        json.dumps(entries[-200:], indent=2, ensure_ascii=False), encoding="utf-8"
    )


def main() -> None:
    style = get_style()
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        fail("GEMINI_API_KEY is not set.")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    used = load_used()
    avoid = [u.get("topic", "") for u in used if u.get("topic")] + [u.get("title", "") for u in used if u.get("title")]

    explicit_topic = os.environ.get("TOPIC", "").strip()
    if explicit_topic:
        topic_line = explicit_topic
    elif style == "kurzgesagt":
        hint = random.choice(KURZ_HINTS)
        topic_line = (
            f"Choose one specific, surprising science, math, or curiosity topic loosely related to "
            f"'{hint}'. Be narrow and concrete (not a broad subject)."
        )
    else:
        hint = random.choice(LOWPOLY_HINTS)
        topic_line = f"Invent an original, relatable, funny or dramatic story built around: {hint}."

    builder = kurz_prompt if style == "kurzgesagt" else lowpoly_prompt
    base_prompt = builder(topic_line, avoid)
    feedback = ""
    result = None

    for attempt in range(1, MAX_ATTEMPTS + 1):
        print(f"[script] attempt {attempt}/{MAX_ATTEMPTS} ({style})", flush=True)
        prompt = base_prompt + feedback
        try:
            raw = call_gemini(api_key, prompt, temperature=min(1.1, 0.9 + 0.05 * attempt))
            data = extract_json(raw)
        except (json.JSONDecodeError, RuntimeError) as exc:
            feedback = f"\n\nYour previous reply could not be used ({exc}). Return ONLY the complete JSON object."
            print(f"[script] unusable reply: {exc}", file=sys.stderr, flush=True)
            continue
        result, errors = validate(data, style)
        if not errors:
            break
        print("[script] validation problems: " + " | ".join(errors[:8]), file=sys.stderr, flush=True)
        feedback = (
            "\n\nYour previous attempt had these problems. Fix all of them and output the full JSON again:\n- "
            + "\n- ".join(errors[:8])
        )
        result = None

    if result is None:
        fail(f"Could not obtain a valid script after {MAX_ATTEMPTS} attempts.")

    SCRIPT_PATH.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    used.append({
        "topic": result["topic"], "title": result["title"], "style": style,
        "date": result["generated_at"],
    })
    save_used(used)
    print(
        f"[script] wrote {SCRIPT_PATH} | '{result['title']}' | {len(result['scenes'])} scenes | "
        f"{result['total_words']} words",
        flush=True,
    )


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
__GENERATE_SCRIPT_PY__

# --------------------------------------------------- scripts/generate_voice.py
cat > scripts/generate_voice.py <<'__GENERATE_VOICE_PY__'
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
            f"Voiceover is {total:.1f}s, above the 90s limit. "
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
__GENERATE_VOICE_PY__

# ------------------------------------------------ scripts/render_kurzgesagt.py
cat > scripts/render_kurzgesagt.py <<'__RENDER_KURZ_PY__'
#!/usr/bin/env python3
"""Flat-vector explainer renderer: SVG scenes driven frame-by-frame in headless Chromium, piped to FFmpeg."""
from __future__ import annotations

import os
import subprocess
import sys
import traceback

from common import (
    HEIGHT, OUTPUT_DIR, PALETTES, SCRIPT_PATH, TIMING_PATH, VOICEOVER_PATH, WIDTH,
    fail, load_json, mux_clips, require_binary,
)

FPS = int(os.environ.get("FPS", "30"))

HTML = r"""<!doctype html>
<html><head><meta charset="utf-8">
<style>
html,body{margin:0;padding:0;width:1080px;height:1920px;overflow:hidden;background:#000}
svg{display:block}
</style></head>
<body>
<svg id="stage" xmlns="http://www.w3.org/2000/svg" width="1080" height="1920" viewBox="0 0 1080 1920">
<defs>
<linearGradient id="bg" x1="0" y1="0" x2="0.3" y2="1"><stop id="bg0" offset="0" stop-color="#000"/><stop id="bg1" offset="1" stop-color="#000"/></linearGradient>
<radialGradient id="glow"><stop offset="0" stop-color="#ffffff" stop-opacity="0.45"/><stop offset="1" stop-color="#ffffff" stop-opacity="0"/></radialGradient>
</defs>
<rect width="1080" height="1920" fill="url(#bg)"/>
<g id="cam"><g id="stars"></g><g id="shapes"></g><g id="waves"></g><g id="hero"></g><g id="orbiters"></g></g>
<g id="headline"></g>
<rect id="fade" width="1080" height="1920" fill="#000" opacity="0"/>
</svg>
<script>
(function(){
const W=1080,H=1920;
const FONT="Poppins, 'Segoe UI', 'DejaVu Sans', 'Liberation Sans', Arial, sans-serif";
const $=id=>document.getElementById(id);
const clamp=(x,a,b)=>Math.min(b,Math.max(a,x));
const ease=t=>t<.5?4*t*t*t:1-Math.pow(-2*t+2,3)/2;
const easeOutBack=t=>{const c1=1.70158,c3=c1+1;return 1+c3*Math.pow(t-1,3)+c1*Math.pow(t-1,2)};
function rng(seed){let a=seed>>>0;return()=>{a|=0;a=a+0x6D2B79F5|0;let t=Math.imul(a^a>>>15,1|a);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296}}
function hex2rgb(h){h=h.replace('#','');return[parseInt(h.slice(0,2),16),parseInt(h.slice(2,4),16),parseInt(h.slice(4,6),16)]}
function mix(a,b,t){const x=hex2rgb(a),y=hex2rgb(b);const m=i=>Math.round(x[i]+(y[i]-x[i])*t);return'#'+[0,1,2].map(i=>m(i).toString(16).padStart(2,'0')).join('')}
function esc(s){return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')}
function wrap(text,max){const w=String(text).toUpperCase().split(/\s+/).filter(Boolean);const lines=[];let cur="";for(const x of w){if((cur+" "+x).trim().length>max&&cur){lines.push(cur);cur=x}else cur=(cur+" "+x).trim()}if(cur)lines.push(cur);return lines.slice(0,3)}

const ICONS={
atom:(t,P)=>{let s='';[0,60,120].forEach((r,i)=>{const th=t*2.2+i*2.1;s+=`<g transform="rotate(${r})"><ellipse rx="92" ry="32" fill="none" stroke="${P.light}" stroke-width="6" opacity=".9"/><circle cx="${92*Math.cos(th)}" cy="${32*Math.sin(th)}" r="10" fill="${[P.a1,P.a2,P.a3][i]}"/></g>`});return s+`<circle r="20" fill="${P.a3}"/><circle r="11" fill="${P.a1}"/>`},
planet:(t,P)=>`<g transform="rotate(-20)"><ellipse rx="100" ry="26" fill="none" stroke="${P.a2}" stroke-width="12" opacity=".9"/><circle r="58" fill="${P.a1}"/><path d="M-52 -26 Q0 -10 52 -26" stroke="${P.a3}" stroke-width="9" fill="none" opacity=".85"/><path d="M-57 10 Q0 26 57 10" stroke="${P.a3}" stroke-width="9" fill="none" opacity=".6"/><circle cx="-22" cy="30" r="8" fill="${P.light}" opacity=".35"/><path d="M-100 0 A100 26 0 0 0 100 0" fill="none" stroke="${P.a2}" stroke-width="12"/></g>`,
star:(t,P)=>{let pts='';for(let i=0;i<10;i++){const r=i%2?40:95,a=-Math.PI/2+i*Math.PI/5;pts+=`${r*Math.cos(a)},${r*Math.sin(a)} `}return`<circle r="110" fill="url(#glow)"/><g transform="rotate(${t*20})"><polygon points="${pts}" fill="${P.a3}" stroke="${P.light}" stroke-width="5" stroke-linejoin="round"/></g><circle r="22" fill="${P.light}" opacity=".6"/>`},
drop:(t,P)=>{const k=(t*0.8)%1;return`<path d="M0 -92 C42 -36 62 -6 62 26 A62 62 0 0 1 -62 26 C-62 -6 -42 -36 0 -92Z" fill="${P.a2}"/><path d="M-30 20 Q-30 50 -6 58" stroke="${P.light}" stroke-width="9" stroke-linecap="round" fill="none" opacity=".7"/><ellipse cy="96" rx="${40+60*k}" ry="${10+14*k}" fill="none" stroke="${P.light}" stroke-width="5" opacity="${1-k}"/>`},
brain:(t,P)=>{const b=1+0.03*Math.sin(t*4);return`<g transform="scale(${b})"><circle cx="-34" cy="-8" r="52" fill="${P.a1}"/><circle cx="34" cy="-8" r="52" fill="${P.a1}"/><circle cx="-20" cy="-48" r="38" fill="${P.a1}"/><circle cx="22" cy="-48" r="38" fill="${P.a1}"/><circle cx="-22" cy="34" r="40" fill="${P.a1}"/><circle cx="22" cy="34" r="40" fill="${P.a1}"/><path d="M0 -84 L0 72" stroke="${P.dark}" stroke-width="6" opacity=".55"/><path d="M-70 -10 Q-48 -34 -26 -10 M-62 30 Q-40 8 -16 30 M26 -10 Q48 -34 70 -10 M16 30 Q40 8 62 30 M-30 -60 Q-12 -76 -6 -56 M30 -60 Q12 -76 6 -56" stroke="${P.dark}" stroke-width="6" fill="none" stroke-linecap="round" opacity=".5"/><circle cx="-34" cy="-8" r="7" fill="${P.a3}" opacity="${.5+.5*Math.sin(t*6)}"/><circle cx="40" cy="20" r="7" fill="${P.a3}" opacity="${.5+.5*Math.sin(t*6+2)}"/></g>`},
clock:(t,P)=>{let ticks='';for(let i=0;i<12;i++)ticks+=`<line x1="0" y1="-70" x2="0" y2="${i%3===0?-52:-60}" transform="rotate(${i*30})" stroke="${P.dark}" stroke-width="${i%3===0?7:4}" stroke-linecap="round"/>`;return`<circle cx="-62" cy="-70" r="16" fill="${P.a3}"/><circle cx="62" cy="-70" r="16" fill="${P.a3}"/><circle r="88" fill="${P.light}" stroke="${P.a1}" stroke-width="12"/>${ticks}<line y2="-58" stroke="${P.a1}" stroke-width="7" stroke-linecap="round" transform="rotate(${t*60})"/><line y2="-36" stroke="${P.dark}" stroke-width="9" stroke-linecap="round" transform="rotate(${t*5})"/><circle r="9" fill="${P.a3}"/>`},
bulb:(t,P)=>{let rays='';for(let i=0;i<8;i++){const g=0.6+0.4*Math.sin(t*5+i);rays+=`<line x1="0" y1="-84" x2="0" y2="${-84-22*g}" transform="translate(0 -14) rotate(${i*45})" stroke="${P.a3}" stroke-width="9" stroke-linecap="round"/>`}return`${rays}<circle cy="-14" r="62" fill="${P.a3}"/><path d="M-30 36 L30 36 L24 56 L-24 56Z" fill="${P.a3}"/><path d="M-14 28 L-14 2 L0 16 L14 2 L14 28" stroke="${P.a1}" stroke-width="6" fill="none" stroke-linejoin="round"/><rect x="-26" y="56" width="52" height="14" rx="5" fill="${P.light}"/><rect x="-20" y="72" width="40" height="12" rx="5" fill="${P.light}" opacity=".8"/><circle cx="-26" cy="-34" r="9" fill="${P.light}" opacity=".6"/>`},
rocket:(t,P)=>{const f=1+0.25*Math.sin(t*30);return`<g transform="translate(0 ${Math.sin(t*5)*4}) rotate(18)"><polygon points="-14,52 0,${52+46*f} 14,52" fill="${P.a3}"/><polygon points="-8,52 0,${52+26*f} 8,52" fill="${P.light}"/><path d="M-34 10 L-62 52 L-30 44Z M34 10 L62 52 L30 44Z" fill="${P.a1}"/><path d="M0 -92 C38 -52 38 14 28 54 L-28 54 C-38 14 -38 -52 0 -92Z" fill="${P.light}"/><path d="M0 -92 C20 -70 28 -50 30 -30 L-30 -30 C-28 -50 -20 -70 0 -92Z" fill="${P.a1}"/><circle cy="-6" r="16" fill="${P.a2}" stroke="${P.dark}" stroke-width="5"/></g>`},
gear:(t,P)=>{let teeth='';for(let i=0;i<8;i++)teeth+=`<rect x="-14" y="-88" width="28" height="30" rx="5" fill="${P.a2}" transform="rotate(${i*45})"/>`;return`<g transform="rotate(${t*30})">${teeth}<circle r="68" fill="${P.a2}"/><circle r="40" fill="${P.dark}" opacity=".35"/><circle r="22" fill="${P.light}"/></g>`},
wave:(t,P)=>{let s='';[[P.a2,0,1],[P.a1,1.2,.8],[P.a3,2.4,.6]].forEach(([c,ph,am],k)=>{let d='';for(let x=-100;x<=100;x+=5){const y=Math.sin(x/22+t*3+ph)*28*am+(k-1)*34;d+=(x===-100?'M':'L')+x+' '+y+' '}s+=`<path d="${d}" fill="none" stroke="${c}" stroke-width="16" stroke-linecap="round"/>`});return s},
earth:(t,P)=>{const off=(t*14)%220;const blob=dx=>`<g transform="translate(${dx} 0)"><path d="M-60 -30 Q-40 -60 -5 -45 Q15 -20 -10 0 Q-30 15 -50 5Z" fill="${P.a3}"/><path d="M30 10 Q60 0 70 30 Q60 60 30 50Z" fill="${P.a3}"/><path d="M-20 40 Q0 30 10 55 Q-5 70 -25 62Z" fill="${P.a3}"/></g>`;return`<defs><clipPath id="ec"><circle r="80"/></clipPath></defs><circle r="80" fill="${P.a2}"/><g clip-path="url(#ec)">${blob(-off)}${blob(220-off)}</g><circle r="80" fill="none" stroke="${P.light}" stroke-width="5" opacity=".6"/><path d="M-50 -50 Q-20 -70 20 -66" stroke="${P.light}" stroke-width="8" stroke-linecap="round" fill="none" opacity=".5"/>`},
cell:(t,P)=>{const w=(a,k)=>a+3*Math.sin(t*3+k);return`<circle r="${w(86,0)}" fill="${P.a1}" opacity=".35" stroke="${P.a1}" stroke-width="7"/><circle cx="12" cy="-4" r="32" fill="${P.a2}"/><circle cx="12" cy="-4" r="12" fill="${P.dark}" opacity=".5"/><ellipse cx="-42" cy="30" rx="18" ry="11" fill="${P.a3}" transform="rotate(${20+10*Math.sin(t*2)} -42 30)"/><circle cx="-34" cy="-42" r="11" fill="${P.a3}"/><circle cx="48" cy="44" r="9" fill="${P.a3}"/><ellipse cx="46" cy="-40" rx="14" ry="8" fill="${P.light}" opacity=".7"/>`},
question:(t,P)=>`<circle r="86" fill="${P.a1}"/><text y="4" text-anchor="middle" dominant-baseline="central" font-family="${FONT}" font-weight="900" font-size="150" fill="${P.light}">?</text><circle cx="62" cy="-62" r="10" fill="${P.a3}" opacity="${.5+.5*Math.sin(t*5)}"/>`
};

function shapeSvg(sh,t,P){
  const x=sh.x+Math.sin(t*0.5+sh.ph)*sh.amp,y=sh.y+Math.cos(t*0.4+sh.ph)*sh.amp,rot=sh.rot+sh.spin*t,c=P[sh.c],s=sh.s;let g='';
  switch(sh.k){
    case 0:g=`<circle r="${s}" fill="${c}"/>`;break;
    case 1:g=`<circle r="${s}" fill="none" stroke="${c}" stroke-width="${s*0.18}"/>`;break;
    case 2:g=`<polygon points="0,${-s} ${s*0.87},${s*0.5} ${-s*0.87},${s*0.5}" fill="${c}"/>`;break;
    case 3:{let p='';for(let i=0;i<6;i++){const a=i*Math.PI/3;p+=`${s*Math.cos(a)},${s*Math.sin(a)} `}g=`<polygon points="${p}" fill="${c}"/>`;break}
    default:g=`<rect x="${-s*0.15}" y="${-s*0.5}" width="${s*0.3}" height="${s}" rx="${s*0.1}" fill="${c}"/><rect x="${-s*0.5}" y="${-s*0.15}" width="${s}" height="${s*0.3}" rx="${s*0.1}" fill="${c}"/>`;
  }
  return`<g transform="translate(${x} ${y}) rotate(${rot})" opacity="${sh.op}">${g}</g>`;
}
function wavePath(y0,amp,freq,ph){let d=`M0 ${H} L0 ${y0}`;for(let x=0;x<=W;x+=30)d+=` L${x} ${y0+Math.sin(x*freq+ph)*amp}`;return d+` L${W} ${H}Z`}

let S=null;
window.setScene=function(cfg){
  const P=Object.assign({},cfg.pal);P.dark=P.bg1;
  S={P:P,icon:cfg.icon,secondary:cfg.secondary||[],motion:cfg.motion,duration:cfg.duration,lines:wrap(cfg.headline||"",13)};
  $("bg0").setAttribute("stop-color",P.bg1);$("bg1").setAttribute("stop-color",P.bg2);
  const r=rng(cfg.seed);
  S.shapes=[];for(let i=0;i<16;i++)S.shapes.push({k:Math.floor(r()*5),x:r()*W,y:r()*1500,s:30+r()*110,rot:r()*360,spin:(r()-.5)*30,ph:r()*6.28,amp:10+r()*30,c:["a1","a2","a3","light"][Math.floor(r()*4)],op:.07+r()*.09});
  S.stars=[];for(let i=0;i<40;i++)S.stars.push({x:r()*W,y:r()*H,s:1.5+r()*3,ph:r()*6.28});
};

window.renderFrame=function(t,p){
  const P=S.P,e=ease(clamp(p,0,1));let sc=1,dx=0,dy=0;
  switch(S.motion){
    case"zoom_in":sc=1+0.16*e;break;
    case"zoom_out":sc=1.16-0.16*e;break;
    case"pan_left":sc=1.12;dx=40-80*e;break;
    case"pan_right":sc=1.12;dx=-40+80*e;break;
    case"pan_up":sc=1.12;dy=50-100*e;break;
    default:sc=1.05;
  }
  $("cam").setAttribute("transform",`translate(540 960) scale(${sc}) translate(-540 -960) translate(${dx} ${dy})`);
  $("stars").innerHTML=S.stars.map(s=>`<circle cx="${s.x}" cy="${s.y}" r="${s.s}" fill="${P.light}" opacity="${.25+.45*Math.abs(Math.sin(t*1.5+s.ph))}"/>`).join('');
  $("shapes").innerHTML=S.shapes.map(sh=>shapeSvg(sh,t,P)).join('');
  $("waves").innerHTML=`<path d="${wavePath(1720,18,0.006,t*0.8)}" fill="${mix(P.bg1,'#000000',0.35)}"/><path d="${wavePath(1790,14,0.008,t*1.1+2)}" fill="${mix(P.bg2,'#000000',0.45)}"/>`;
  const pop=easeOutBack(clamp(t/0.7,0,1)),bob=Math.sin(t*1.6)*14,rot=Math.sin(t*0.9)*3;
  const iconFn=ICONS[S.icon]||ICONS.question;
  $("hero").innerHTML=`<circle cx="540" cy="820" r="${380*pop}" fill="${P.light}" opacity=".07"/><circle cx="540" cy="820" r="${290*pop}" fill="${P.light}" opacity=".08"/><g transform="translate(540 ${820+bob}) rotate(${rot}) scale(${3.0*Math.max(pop,0.001)})">${iconFn(t,P)}</g>`;
  let orb='';
  S.secondary.slice(0,2).forEach((name,k)=>{
    const fn=ICONS[name];if(!fn)return;
    const a=t*0.8+k*Math.PI,pk=easeOutBack(clamp((t-0.3-0.2*k)/0.6,0,1));
    orb+=`<g transform="translate(${540+400*Math.cos(a)} ${820+150*Math.sin(a)}) scale(${0.95*Math.max(pk,0.001)})">${fn(t+k,P)}</g>`;
  });
  $("orbiters").innerHTML=orb;
  const lines=S.lines,fs=lines.length>2?88:104,ta=clamp((t-0.35)/0.5,0,1),a=easeOutBack(ta),op=clamp((t-0.35)/0.25,0,1);
  let h=`<g opacity="${op}" transform="translate(0 ${(1-a)*60})">`;
  lines.forEach((ln,i)=>{h+=`<text x="540" y="${1380+i*fs*1.12}" text-anchor="middle" font-family="${FONT}" font-weight="800" font-size="${fs}" fill="${P.light}" stroke="${P.bg1}" stroke-width="12" stroke-linejoin="round" paint-order="stroke">${esc(ln)}</text>`});
  h+=`<rect x="${540-110*a}" y="${1380+(lines.length-1)*fs*1.12+34}" width="${220*a}" height="12" rx="6" fill="${P.a3}"/></g>`;
  $("headline").innerHTML=h;
  $("fade").setAttribute("opacity",String(0.65*(1-clamp(t/0.25,0,1))));
};
window.__ready=true;
})();
</script></body></html>
"""


def render_scene(page, cfg: dict, n_frames: int, fps: int, out_path) -> None:
    page.evaluate("cfg => window.setScene(cfg)", cfg)
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(fps),
        "-c:v", "mjpeg", "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-r", str(fps), "-movflags", "+faststart", str(out_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for i in range(n_frames):
            t = i / fps
            p = i / max(1, n_frames - 1)
            page.evaluate("([t, p]) => window.renderFrame(t, p)", [t, p])
            proc.stdin.write(page.screenshot(type="jpeg", quality=90))
        proc.stdin.close()
    except BrokenPipeError:
        pass
    finally:
        if proc.poll() is None and proc.stdin and not proc.stdin.closed:
            try:
                proc.stdin.close()
            except OSError:
                pass
    err = proc.stderr.read().decode(errors="replace")
    if proc.wait() != 0:
        raise RuntimeError(f"ffmpeg failed while encoding {out_path}:\n{err[-2000:]}")


def main() -> None:
    script = load_json(SCRIPT_PATH)
    timing = load_json(TIMING_PATH)
    if script.get("style") != "kurzgesagt":
        fail("script.json was not generated with VIDEO_STYLE=kurzgesagt.")
    scenes, timed = script["scenes"], timing["scenes"]
    if len(scenes) != len(timed):
        fail("script.json and timing.json disagree on the number of scenes.")
    if not VOICEOVER_PATH.exists():
        fail(f"Missing {VOICEOVER_PATH}. Run scripts/generate_voice.py first.")
    require_binary("ffmpeg")
    require_binary("ffprobe")

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        fail("Playwright is not installed. Run: pip install -r requirements.txt && playwright install --with-deps chromium")

    clip_dir = OUTPUT_DIR / "clips_kurzgesagt"
    clip_dir.mkdir(parents=True, exist_ok=True)
    clips = []

    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(args=["--no-sandbox", "--disable-gpu", "--font-render-hinting=none"])
        except Exception as exc:  # noqa: BLE001
            fail(f"Could not launch Chromium (run 'playwright install --with-deps chromium'): {exc}")
        try:
            page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=1)
            page.set_content(HTML)
            page.wait_for_function("window.__ready === true", timeout=30000)
            page.evaluate("document.fonts.ready")

            for i, (scene, tm) in enumerate(zip(scenes, timed)):
                f0, f1 = round(tm["start"] * FPS), round(tm["end"] * FPS)
                n_frames = max(1, f1 - f0)
                cfg = {
                    "pal": PALETTES[scene["palette"]],
                    "icon": scene["icon"],
                    "secondary": scene.get("secondary_icons", []),
                    "motion": scene["motion"],
                    "headline": scene.get("headline", ""),
                    "seed": i * 7919 + 13,
                    "duration": n_frames / FPS,
                }
                out = clip_dir / f"scene_{i + 1:02d}.mp4"
                print(f"[kurz] scene {i + 1}/{len(scenes)}: {n_frames} frames", flush=True)
                render_scene(page, cfg, n_frames, FPS, out)
                clips.append(out)
        finally:
            browser.close()

    mux_clips(clips, VOICEOVER_PATH, OUTPUT_DIR / "final_kurzgesagt.mp4")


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
__RENDER_KURZ_PY__

# ---------------------------------------------- scripts/render_lowpoly3d.py
cat > scripts/render_lowpoly3d.py <<'__RENDER_LOWPOLY_PY__'
#!/usr/bin/env python3
"""Low-poly 3D renderer (single file, two modes).

* Plain Python  -> orchestrator: builds per-frame lip-sync data from the voiceover, launches
                   `blender --background --python scripts/render_lowpoly3d.py -- job.json`
                   once per scene, encodes frames with FFmpeg, and muxes the final video.
* Inside Blender -> builds the procedural set and character rigs, then renders every frame.

Env knobs: RENDER_FPS (15), RENDER_SAMPLES (8), RENDER_SCALE (100), BLENDER_BIN (blender).
"""
from __future__ import annotations

import json
import math
import os
import random
import sys
import traceback
from pathlib import Path

try:
    import bpy
    import bmesh
    IN_BLENDER = True
except ImportError:
    IN_BLENDER = False

SCENE = None
_MATS: dict = {}
_MESHES: dict = {}


# =============================================================== BLENDER SIDE
def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_rgba(h: str):
    h = h.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    return (srgb_to_linear(r), srgb_to_linear(g), srgb_to_linear(b), 1.0)


def shade(hexcol: str, f: float) -> str:
    h = hexcol.lstrip("#")
    vals = [max(0, min(255, int(int(h[i:i + 2], 16) * f))) for i in (0, 2, 4)]
    return "#%02x%02x%02x" % tuple(vals)


def safe_set(obj, attr, value):
    try:
        setattr(obj, attr, value)
    except Exception:  # noqa: BLE001
        pass


def set_input(node, name, value):
    sock = node.inputs.get(name)
    if sock is not None:
        sock.default_value = value


def get_mat(hexcol: str, emit: float = 0.0):
    key = (hexcol, emit)
    if key in _MATS:
        return _MATS[key]
    mat = bpy.data.materials.new(f"m_{hexcol}_{emit}")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    rgba = hex_rgba(hexcol)
    set_input(bsdf, "Base Color", rgba)
    set_input(bsdf, "Roughness", 1.0)
    set_input(bsdf, "Specular IOR Level", 0.0)
    set_input(bsdf, "Specular", 0.0)
    if emit > 0:
        set_input(bsdf, "Emission Color", rgba)
        set_input(bsdf, "Emission", rgba)
        set_input(bsdf, "Emission Strength", emit)
    _MATS[key] = mat
    return mat


def base_mesh(kind: str):
    if kind in _MESHES:
        return _MESHES[kind]
    mesh = bpy.data.meshes.new(f"base_{kind}")
    if kind == "box":
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0)
        bm.to_mesh(mesh)
        bm.free()
    else:
        n = 8
        verts = []
        for z in (-0.5, 0.5):
            for i in range(n):
                a = 2 * math.pi * i / n
                verts.append((0.5 * math.cos(a), 0.5 * math.sin(a), z))
        faces = [(i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)]
        faces.append(tuple(reversed(range(n))))
        faces.append(tuple(range(n, 2 * n)))
        mesh.from_pydata(verts, [], faces)
        mesh.update()
    _MESHES[kind] = mesh
    return mesh


def new_obj(name, data):
    obj = bpy.data.objects.new(name, data)
    SCENE.collection.objects.link(obj)
    return obj


def prim(kind, name, loc, dims, color, parent=None, emit=0.0, rot=(0.0, 0.0, 0.0)):
    mesh = base_mesh(kind).copy()
    mesh.materials.append(get_mat(color, emit))
    obj = new_obj(name, mesh)
    obj.location = loc
    obj.scale = dims
    obj.rotation_euler = rot
    if parent is not None:
        obj.parent = parent
    return obj


def box(name, loc, dims, color, parent=None, emit=0.0, rot=(0.0, 0.0, 0.0)):
    return prim("box", name, loc, dims, color, parent, emit, rot)


def cyl(name, loc, dims, color, parent=None, emit=0.0):
    return prim("cyl", name, loc, dims, color, parent, emit)


def empty(name, loc, parent=None):
    obj = new_obj(name, None)
    obj.location = loc
    if parent is not None:
        obj.parent = parent
    return obj


# ----------------------------------------------------------------- characters
class Character:
    def __init__(self, name, spec, x, y, yaw):
        self.name = name
        self.phase = (sum(ord(c) for c in name) % 17) * 0.37
        skin, shirt, pants, hair = spec["skin"], spec["shirt"], spec["pants"], spec["hair"]
        self.root = empty(f"{name}_root", (x, y, 0.0))
        self.root.rotation_euler = (0.0, 0.0, yaw)
        r = self.root

        box(f"{name}_torso", (0, 0, 1.05), (0.78, 0.42, 0.85), shirt, r)
        for sx in (-1, 1):
            box(f"{name}_leg", (sx * 0.2, 0, 0.4), (0.3, 0.34, 0.8), pants, r)
            box(f"{name}_shoe", (sx * 0.2, -0.05, 0.06), (0.32, 0.46, 0.12), "#1b1b1b", r)

        self.arm_l = empty(f"{name}_armL", (-0.54, 0, 1.4), r)
        self.arm_r = empty(f"{name}_armR", (0.54, 0, 1.4), r)
        for arm in (self.arm_l, self.arm_r):
            box(f"{name}_sleeve", (0, 0, -0.38), (0.24, 0.26, 0.78), shirt, arm)
            box(f"{name}_hand", (0, 0, -0.84), (0.22, 0.22, 0.2), skin, arm)

        self.head = empty(f"{name}_head", (0, 0, 1.475), r)
        h = self.head
        box(f"{name}_skull", (0, 0, 0.38), (0.74, 0.7, 0.74), skin, h)
        box(f"{name}_nose", (0, -0.38, 0.32), (0.12, 0.1, 0.14), shade(skin, 0.86), h)

        self.eyes, self.brows = [], []
        for sx in (-1, 1):
            eye = empty(f"{name}_eye", (sx * 0.17, -0.36, 0.45), h)
            box(f"{name}_eyewhite", (0, 0, 0), (0.19, 0.04, 0.2), "#ffffff", eye)
            box(f"{name}_pupil", (0, -0.025, 0), (0.1, 0.04, 0.13), "#111111", eye)
            self.eyes.append(eye)
            brow = box(f"{name}_brow", (sx * 0.17, -0.36, 0.63), (0.21, 0.04, 0.05), shade(hair, 0.8), h)
            self.brows.append(brow)
        self.mouth = box(f"{name}_mouth", (0, -0.355, 0.2), (0.26, 0.04, 0.03), "#3b0d0d", h)

        style = spec["hair_style"]
        if style == "long":
            box(f"{name}_hairtop", (0, 0.0, 0.76), (0.8, 0.76, 0.18), hair, h)
            box(f"{name}_hairback", (0, 0.38, 0.1), (0.82, 0.16, 1.2), hair, h)
            for sx in (-1, 1):
                box(f"{name}_hairside", (sx * 0.42, 0.1, 0.3), (0.1, 0.5, 0.9), hair, h)
        elif style == "cap":
            box(f"{name}_cap", (0, 0.0, 0.8), (0.82, 0.8, 0.2), hair, h)
            box(f"{name}_brim", (0, -0.5, 0.72), (0.7, 0.45, 0.06), shade(hair, 0.85), h)
        else:
            box(f"{name}_hairtop", (0, 0.0, 0.76), (0.8, 0.76, 0.18), hair, h)
            box(f"{name}_hairback", (0, 0.37, 0.4), (0.8, 0.12, 0.7), hair, h)
            for sx in (-1, 1):
                box(f"{name}_hairside", (sx * 0.4, 0.0, 0.62), (0.1, 0.6, 0.3), hair, h)

    def pose(self, t, active, amp):
        ph = self.phase
        if active:
            self.head.rotation_euler = (
                0.05 * math.sin(t * 9 + ph) * amp - 0.04 * amp,
                0.04 * math.sin(t * 2.1 + ph),
                0.07 * math.sin(t * 3.3 + ph),
            )
            self.root.location.z = 0.03 * amp
            self.arm_l.rotation_euler = (-0.35 * amp * (0.5 + 0.5 * math.sin(t * 5 + ph)), 0.0, -0.1)
            self.arm_r.rotation_euler = (-0.5 * amp * (0.5 + 0.5 * math.sin(t * 4.2 + ph + 1.0)), 0.0, 0.1)
            self.mouth.scale = (0.26 * (0.9 + 0.25 * amp), 0.04, 0.03 + 0.2 * amp)
            raise_by = 0.03 * amp
        else:
            self.head.rotation_euler = (
                0.03 * math.sin(t * 1.7 + ph), 0.05 * math.sin(t * 0.9 + ph), 0.03 * math.sin(t * 1.3 + ph)
            )
            self.root.location.z = 0.0
            self.arm_l.rotation_euler = (-0.04 + 0.03 * math.sin(t * 1.4 + ph), 0.0, -0.06)
            self.arm_r.rotation_euler = (-0.04 + 0.03 * math.sin(t * 1.2 + ph + 1.0), 0.0, 0.06)
            self.mouth.scale = (0.26, 0.04, 0.03)
            raise_by = 0.0
        for brow in self.brows:
            brow.location.z = 0.63 + raise_by
        blink = ((t + ph) % 3.6) < 0.14
        for eye in self.eyes:
            eye.scale = (1.0, 1.0, 0.1 if blink else 1.0)


# ------------------------------------------------------------------ sets
def room(wall, floor):
    box("Floor", (0, 1, -0.1), (44, 20, 0.2), floor)
    box("Wall", (0, 3.8, 5.5), (44, 0.3, 13), wall)
    box("Skirting", (0, 3.62, 0.15), (44, 0.08, 0.3), shade(wall, 0.82))


def set_bedroom(rnd):
    room("#bde0fe", "#b08968")
    box("Rug", (0, 0.4, 0.015), (7.5, 4.2, 0.03), "#ffafcc")
    box("Bed", (-3.2, 2.3, 0.45), (2.6, 2.8, 0.9), "#e5989b")
    box("Mattress", (-3.2, 2.3, 1.0), (2.4, 2.6, 0.25), "#ffe5ec")
    box("Pillow", (-3.2, 3.3, 1.25), (1.5, 0.6, 0.3), "#ffffff")
    box("WindowFrame", (3.0, 3.6, 3.3), (2.4, 0.1, 2.8), "#ffffff")
    box("Window", (3.0, 3.54, 3.3), (2.1, 0.1, 2.5), "#a2d2ff", emit=1.5)
    box("PosterA", (0, 3.6, 3.6), (1.6, 0.06, 2.2), "#ffd166")
    box("PosterB", (0, 3.56, 3.6), (1.3, 0.06, 1.8), "#ef476f")
    box("Nightstand", (-1.2, 3.2, 0.4), (0.8, 0.6, 0.8), "#8d5a3b")
    box("LampBase", (-1.2, 3.2, 1.0), (0.3, 0.3, 0.4), "#ffd166", emit=2.0)
    return "#dfeeff"


def set_office(rnd):
    room("#e9ecef", "#6c757d")
    box("Carpet", (0, 0.5, 0.015), (9, 5, 0.03), "#495057")
    box("Desk", (0, 2.9, 0.95), (7, 1.3, 0.14), "#8d6e63")
    for sx in (-3.2, 3.2):
        box("DeskLeg", (sx, 2.9, 0.45), (0.2, 1.1, 0.9), "#6d4c41")
    for i, sx in enumerate((-1.5, 1.5)):
        box("MonitorStand", (sx, 3.1, 1.15), (0.2, 0.2, 0.4), "#343a40")
        box("Monitor", (sx, 3.05, 1.95), (1.7, 0.08, 1.0), "#48cae4" if i == 0 else "#90e0ef", emit=1.6)
    box("Whiteboard", (-4.4, 3.58, 3.4), (2.6, 0.06, 1.8), "#ffffff")
    for k in range(4):
        box("Scribble", (-4.9 + k * 0.6, 3.54, 3.4 + 0.3 * ((k % 2) - 0.5)), (0.45, 0.04, 0.08),
            ["#ef476f", "#118ab2", "#06d6a0", "#ffd166"][k])
    cyl("Pot", (4.4, 2.8, 0.4), (0.7, 0.7, 0.8), "#c1666b")
    box("Leaves", (4.4, 2.8, 1.2), (0.9, 0.9, 0.9), "#52b788")
    box("Frame", (3.4, 3.58, 3.6), (1.4, 0.06, 1.0), "#ffd166")
    return "#e8eef5"


def set_street(rnd):
    box("Road", (0, 0, -0.1), (44, 20, 0.2), "#3a3f45")
    box("Sidewalk", (0, 2.6, 0.05), (44, 2.4, 0.2), "#9aa5b1")
    box("Stripe", (0, -2.5, 0.005), (44, 0.2, 0.02), "#f1f1f1")
    palette = ["#e76f51", "#f4a261", "#2a9d8f", "#457b9d", "#8d99ae", "#e9c46a"]
    for x in range(-15, 16, 3):
        h = rnd.uniform(6, 13)
        col = rnd.choice(palette)
        box("Building", (x, 4.9, h / 2), (2.9, 2.4, h), col)
        z = 1.6
        while z < h - 0.8:
            for wx in (-0.7, 0.7):
                lit = rnd.random() < 0.55
                box("Win", (x + wx, 3.68, z), (0.6, 0.05, 0.7), "#ffe9a8" if lit else "#6c7a89",
                    emit=1.8 if lit else 0.0)
            z += 1.7
    for sx in (-4.5, 4.5):
        cyl("Pole", (sx, 2.4, 2.0), (0.14, 0.14, 4.0), "#343a40")
        box("LampHead", (sx, 2.4, 4.1), (0.6, 0.4, 0.2), "#ffe9a8", emit=3.0)
    return "#9bd1ff"


def set_cafe(rnd):
    room("#ffe8d6", "#6b705c")
    box("Counter", (0, 2.9, 0.6), (6.5, 1.0, 1.2), "#7f5539")
    box("CounterTop", (0, 2.9, 1.25), (6.7, 1.15, 0.12), "#e6ccb2")
    box("Machine", (-1.6, 3.1, 1.75), (0.9, 0.6, 0.8), "#adb5bd")
    for k in range(4):
        box("Shelf", (-3.0 + k * 2.0, 3.55, 2.8), (1.7, 0.25, 0.1), "#7f5539")
        box("Jar", (-3.0 + k * 2.0, 3.5, 3.1), (0.5, 0.3, 0.5), rnd.choice(["#e07a5f", "#81b29a", "#f2cc8f"]))
    for sx in (-4.8, 4.8):
        cyl("TableLeg", (sx, 1.6, 0.4), (0.14, 0.14, 0.8), "#343a40")
        cyl("TableTop", (sx, 1.6, 0.85), (1.1, 1.1, 0.1), "#dda15e")
    for sx in (-2.4, 0, 2.4):
        box("Pendant", (sx, 2.4, 5.2), (0.5, 0.5, 0.35), "#ffd166", emit=3.0)
        box("Wire", (sx, 2.4, 6.4), (0.04, 0.04, 2.2), "#222222")
    box("Menu", (3.6, 3.58, 3.4), (2.2, 0.06, 1.4), "#2b2d42")
    return "#ffe9d6"


def set_school(rnd):
    room("#fefae0", "#ccd5ae")
    for k in range(-6, 7):
        col = "#457b9d" if k % 2 == 0 else "#2a9d8f"
        box("Locker", (k * 1.05, 3.25, 1.8), (1.0, 0.5, 3.6), col)
        box("Vent", (k * 1.05, 2.98, 3.1), (0.6, 0.04, 0.2), shade(col, 0.6))
        box("Handle", (k * 1.05 + 0.3, 2.97, 1.7), (0.06, 0.04, 0.3), "#dee2e6")
    cyl("ClockFace", (0, 3.0, 4.6), (1.1, 1.1, 0.1), "#ffffff")
    box("ClockHand", (0, 2.93, 4.75), (0.06, 0.04, 0.4), "#111111")
    box("Banner", (-3.5, 3.58, 5.2), (2.6, 0.06, 0.8), "#ef476f")
    box("Bench", (4.2, 1.2, 0.35), (2.0, 0.6, 0.12), "#bc6c25")
    return "#f4f1de"


SET_BUILDERS = {
    "bedroom": set_bedroom, "office": set_office, "street": set_street,
    "cafe": set_cafe, "school": set_school,
}


# ---------------------------------------------------------------- scene setup
def configure_render(sc, job):
    sc.render.engine = "CYCLES"
    cy = sc.cycles
    safe_set(cy, "device", "CPU")
    safe_set(cy, "samples", int(job["samples"]))
    safe_set(cy, "use_denoising", True)
    safe_set(cy, "denoiser", "OPENIMAGEDENOISE")
    for attr, val in (
        ("max_bounces", 3), ("diffuse_bounces", 2), ("glossy_bounces", 0),
        ("transmission_bounces", 0), ("volume_bounces", 0), ("transparent_max_bounces", 0),
        ("caustics_reflective", False), ("caustics_refractive", False),
    ):
        safe_set(cy, attr, val)
    sc.render.resolution_x = 1080
    sc.render.resolution_y = 1920
    sc.render.resolution_percentage = int(job["scale"])
    sc.render.fps = int(job["fps"])
    sc.render.use_persistent_data = True
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    safe_set(sc.render.image_settings, "compression", 15)
    safe_set(sc.render, "film_transparent", False)
    safe_set(sc.view_settings, "view_transform", "Standard")
    safe_set(sc.view_settings, "look", "None")


def set_world(hexcol):
    world = bpy.data.worlds.new("World")
    world.use_nodes = True
    SCENE.world = world
    bg = world.node_tree.nodes.get("Background")
    bg.inputs[0].default_value = hex_rgba(hexcol)
    bg.inputs[1].default_value = 0.6


def add_sun():
    data = bpy.data.lights.new("Sun", "SUN")
    data.energy = 1.0
    safe_set(data, "angle", math.radians(8))
    sun = new_obj("Sun", data)
    sun.rotation_euler = (math.radians(58), 0.0, math.radians(-28))


def build_and_render(job):
    global SCENE
    SCENE = bpy.context.scene
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    configure_render(SCENE, job)

    rnd = random.Random(job["seed"])
    sdef = job["scene"]
    set_world(SET_BUILDERS[sdef["setting"]](rnd))
    add_sun()

    names = sdef["visible_characters"]
    n = len(names)
    cam_type = sdef["camera"]
    side = job["side"]
    spacing = 1.15 if cam_type == "close" else 1.2
    span = (n - 1) * spacing + 1.5
    margin = {"wide": 1.35, "medium": 1.15, "close": 1.0}[cam_type]
    dist0 = max(4.0, span * margin / 0.4095)
    target_z = {"wide": 1.3, "medium": 1.35, "close": 1.5}[cam_type]
    cam_h = {"wide": 1.0, "medium": 0.6, "close": 0.3}[cam_type]
    cam_x0 = side * 0.5

    chars = []
    for i, name in enumerate(names):
        x = (i - (n - 1) / 2.0) * spacing
        y = 0.25 if (n == 3 and i == 1) else 0.0
        # Yaw so the front (-Y) points at the camera, plus a small 3/4 offset (max ~20 deg).
        yaw = math.atan2(cam_x0 - x, dist0 + y) + 0.35 * (1 if i % 2 == 0 else -1) * 0.8
        chars.append(Character(name, job["characters"][name], x, y, yaw))

    cx = 0.0
    cam_data = bpy.data.cameras.new("Cam")
    cam_data.sensor_fit = "VERTICAL"
    cam_data.sensor_height = 24.0
    cam_data.lens = 12.0 / math.tan(math.radians(20.0))
    cam_data.clip_end = 200.0
    cam = new_obj("Cam", cam_data)
    SCENE.camera = cam
    target = empty("Target", (cx, 0.0, target_z))
    con = cam.constraints.new("TRACK_TO")
    con.target = target
    con.track_axis = "TRACK_NEGATIVE_Z"
    con.up_axis = "UP_Y"

    out_dir = job["out_dir"]
    os.makedirs(out_dir, exist_ok=True)
    frames = job["frames"]
    for k, fr in enumerate(frames):
        t = fr["t"]
        p = min(1.0, t / max(job["duration"], 0.001))
        for ch in chars:
            active = fr["speaker"] == ch.name
            ch.pose(t, active, fr["amp"] if active else 0.0)
        dist = dist0 * (1.05 - 0.10 * p)
        cam.location = (cam_x0 - side * 0.5 * p, -dist, target_z + cam_h)
        SCENE.render.filepath = os.path.join(out_dir, f"frame_{k + 1:05d}.png")
        bpy.ops.render.render(write_still=True)
        if k % 10 == 0 or k == len(frames) - 1:
            print(f"[render] scene {job['scene_index'] + 1} frame {k + 1}/{len(frames)}", flush=True)


def blender_main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not argv:
        raise SystemExit("Job file argument missing.")
    with open(argv[0], "r", encoding="utf-8") as fh:
        job = json.load(fh)
    try:
        build_and_render(job)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        sys.exit(1)


# ============================================================ ORCHESTRATOR SIDE
def orchestrate():
    import shutil
    import subprocess
    from collections import deque

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import numpy as np
    import soundfile as sf
    from common import (
        CHARACTERS, OUTPUT_DIR, SCRIPT_PATH, TIMING_PATH, VOICEOVER_PATH,
        fail, load_json, mux_clips, require_binary, run,
    )

    fps = int(os.environ.get("RENDER_FPS", "15"))
    samples = int(os.environ.get("RENDER_SAMPLES", "8"))
    scale = int(os.environ.get("RENDER_SCALE", "100"))
    blender = require_binary(os.environ.get("BLENDER_BIN", "blender"))
    require_binary("ffmpeg")
    require_binary("ffprobe")

    script = load_json(SCRIPT_PATH)
    timing = load_json(TIMING_PATH)
    if script.get("style") != "lowpoly3d":
        fail("script.json was not generated with VIDEO_STYLE=lowpoly3d.")
    scenes, timed = script["scenes"], timing["scenes"]
    if len(scenes) != len(timed):
        fail("script.json and timing.json disagree on the number of scenes.")
    if not VOICEOVER_PATH.exists():
        fail(f"Missing {VOICEOVER_PATH}. Run scripts/generate_voice.py first.")

    audio, sr = sf.read(str(VOICEOVER_PATH), dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    total_frames = int(math.ceil(len(audio) / sr * fps)) + 2
    rms = np.zeros(total_frames, dtype=np.float32)
    for g in range(total_frames):
        seg = audio[int(g * sr / fps): int((g + 1) * sr / fps)]
        rms[g] = float(np.sqrt(np.mean(seg ** 2))) if seg.size else 0.0
    voiced = rms[rms > 0.01]
    norm = float(np.percentile(voiced, 90)) if voiced.size else 1.0
    norm = max(norm, 1e-4)

    work = OUTPUT_DIR / "lowpoly_work"
    clip_dir = OUTPUT_DIR / "clips_lowpoly3d"
    work.mkdir(parents=True, exist_ok=True)
    clip_dir.mkdir(parents=True, exist_ok=True)
    clips = []

    for i, (scene, tm) in enumerate(zip(scenes, timed)):
        f0, f1 = round(tm["start"] * fps), round(tm["end"] * fps)
        n_frames = max(1, f1 - f0)
        frames = []
        for k in range(n_frames):
            g = f0 + k
            center = (g + 0.5) / fps
            speaker = None
            for ln in tm["lines"]:
                if ln["start"] <= center < ln["end"]:
                    speaker = ln["speaker"]
            amp = float(min(1.0, (rms[min(g, total_frames - 1)] / norm)) ** 0.8) if speaker else 0.0
            frames.append({"t": center - tm["start"], "speaker": speaker, "amp": amp})

        frame_dir = work / f"frames_{i + 1:02d}"
        shutil.rmtree(frame_dir, ignore_errors=True)
        job = {
            "scene_index": i,
            "scene": {
                "setting": scene["setting"], "camera": scene["camera"],
                "visible_characters": scene["visible_characters"],
            },
            "characters": {n: CHARACTERS[n] for n in scene["visible_characters"]},
            "frames": frames,
            "duration": n_frames / fps,
            "fps": fps, "samples": samples, "scale": scale,
            "side": 1 if i % 2 == 0 else -1,
            "seed": i * 7919 + 13,
            "out_dir": str(frame_dir),
        }
        job_path = work / f"job_{i + 1:02d}.json"
        job_path.write_text(json.dumps(job), encoding="utf-8")

        print(f"[lowpoly] scene {i + 1}/{len(scenes)}: {n_frames} frames at {fps}fps", flush=True)
        cmd = [
            blender, "--background", "--factory-startup", "--python-exit-code", "1",
            "--python", str(Path(__file__).resolve()), "--", str(job_path),
        ]
        tail = deque(maxlen=40)
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        except OSError as exc:
            fail(f"Could not launch Blender: {exc}")
        for line in proc.stdout:
            tail.append(line.rstrip())
            if line.startswith("[render]"):
                print(line.rstrip(), flush=True)
        if proc.wait() != 0:
            fail(f"Blender failed on scene {i + 1}:\n" + "\n".join(tail))

        produced = sorted(frame_dir.glob("frame_*.png"))
        if len(produced) != n_frames:
            fail(f"Scene {i + 1}: expected {n_frames} frames, Blender produced {len(produced)}.\n" + "\n".join(tail))

        clip = clip_dir / f"scene_{i + 1:02d}.mp4"
        run(
            ["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps),
             "-i", frame_dir / "frame_%05d.png",
             "-vf", "scale=1080:1920:flags=lanczos,fps=30,format=yuv420p",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-r", "30", clip],
            f"encoding scene {i + 1}",
        )
        shutil.rmtree(frame_dir, ignore_errors=True)
        clips.append(clip)

    mux_clips(clips, VOICEOVER_PATH, OUTPUT_DIR / "final_lowpoly3d.mp4")


if __name__ == "__main__":
    if IN_BLENDER:
        blender_main()
    else:
        try:
            orchestrate()
        except KeyboardInterrupt:
            print("ERROR: Interrupted.", file=sys.stderr)
            sys.exit(130)
        except SystemExit:
            raise
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            print(f"ERROR: Unexpected error: {exc}", file=sys.stderr)
            sys.exit(1)
__RENDER_LOWPOLY_PY__

# ------------------------------------------------ .github/workflows/phase1.yml
cat > .github/workflows/phase1.yml <<'__WORKFLOW__'
name: phase1-generate-video

on:
  workflow_dispatch:
    inputs:
      style:
        description: "Video style"
        required: true
        default: "kurzgesagt"
        type: choice
        options:
          - kurzgesagt
          - lowpoly3d
      topic:
        description: "Optional topic / story seed (leave empty for auto)"
        required: false
        default: ""

jobs:
  generate:
    runs-on: ubuntu-latest
    timeout-minutes: 340
    env:
      VIDEO_STYLE: ${{ inputs.style }}
      TOPIC: ${{ inputs.topic }}
      GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: "3.11"
          cache: pip

      - name: System packages
        run: |
          sudo apt-get update
          sudo apt-get install -y ffmpeg espeak-ng libsndfile1
          if [ "$VIDEO_STYLE" = "lowpoly3d" ]; then sudo apt-get install -y blender; fi

      - name: Python packages
        run: |
          python -m pip install --upgrade pip
          pip install torch --index-url https://download.pytorch.org/whl/cpu
          pip install -r requirements.txt
          python -m spacy download en_core_web_sm || true

      - name: Playwright browser
        if: ${{ inputs.style == 'kurzgesagt' }}
        run: playwright install --with-deps chromium

      - name: Generate script
        run: python scripts/generate_script.py

      - name: Generate voiceover
        run: python scripts/generate_voice.py

      - name: Render video
        run: |
          if [ "$VIDEO_STYLE" = "lowpoly3d" ]; then
            python scripts/render_lowpoly3d.py
          else
            python scripts/render_kurzgesagt.py
          fi

      - uses: actions/upload-artifact@v4
        with:
          name: short-${{ inputs.style }}
          path: |
            output/final_*.mp4
            output/script.json
            output/timing.json
__WORKFLOW__

chmod +x scripts/*.py
echo "Phase 1 scaffold written. Next: add GEMINI_API_KEY as a repository secret and run the 'phase1-generate-video' workflow."
