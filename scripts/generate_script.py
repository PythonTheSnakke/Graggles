MODEL_FALLBACKS = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-helium"]
#!/usr/bin/env python3
MODEL_FALLBACKS = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-helium"]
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
MODEL_FALLBACKSS = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-helium"]
MAX_ATTEMPTS = 5
# At Kokoro speed 1.22 this lands the audio between roughly 64 and 85 seconds.
HARD_MIN_WORDS, HARD_MAX_WORDS = 220, 300
TARGET_LOW, TARGET_HIGH = 250, 280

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
                "narration": "One punchy spoken sentence for this 4-second visual beat.",
                "headline": "ONE TO THREE WORDS",
                "palette": "deep_space",
                "motion": "zoom_in",
                "svg_layers": "<circle cx=\"0\" cy=\"0\" r=\"160\" fill=\"#ff5d8f\"/><circle cx=\"0\" cy=\"0\" r=\"90\" fill=\"#ffd23f\"/>"
            }
        ],
    }
    return f"""Write a fast-paced educational short-video script AND custom flat-vector SVG illustrations in the iconic Kurzgesagt style.

TOPIC: {topic_line}
Already covered recently (do NOT repeat): {json.dumps(avoid[-40:])}

STRUCTURE & PACING (14 to 18 rapid visual beats):
- Break the video into 14 to 18 short, rapid visual beats (1 beat = 1 to 2 short spoken sentences, lasting ~3.5 to 5 seconds each).
- Scene 1 is a hook of fewer than 12 words: a surprising claim, weird question, or "wait, what?" fact.
- Middle beats each escalate the explanation with concrete numbers, comparisons, or visual metaphors. Aim for 14 to 20 spoken words per beat.
- The final beat lands a punchy payoff and loops back to the hook.
- TOTAL narration across all beats must be {TARGET_LOW}-{TARGET_HIGH} words (hard limits {HARD_MIN_WORDS}-{HARD_MAX_WORDS}). Count carefully.
- Every claim must be factually correct and specific.

{HUMAN_RULES}

CUSTOM KURZGESAGT VECTOR ART (`svg_layers` per beat):
- For EVERY beat, write custom, rich flat-vector SVG markup inside `svg_layers` that directly illustrates what is being said in that exact sentence!
- Coordinate system: centered at (0, 0), safe drawing box from -360 to +360 in X and -420 to +420 in Y.
- Use clean geometric shapes (<circle>, <ellipse>, <rect>, <polygon>, <path>, <line>, <g>) with bold flat fills, crisp thick strokes, layered depth, glowing halos, stars/particles, scale comparisons, or cute geometric Kurzgesagt-style birds/planets/atoms/charts.
- Use vibrant Kurzgesagt colors (#ff5d8f, #43d9ff, #ffd23f, #06d6a0, #ff9f1c, #f4f1ff, #7209b7).
- Keep `svg_layers` self-contained valid SVG elements (no <svg> wrapper tag, no <script>, no external URLs, no <text> tags inside `svg_layers`).
- Also provide `headline` (1 to 3 uppercase words summarizing the beat), `palette` (one of {list(PALETTES)}), and `motion` (one of {MOTIONS}).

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
- Every scene has 2 to 5 lines of dialogue (write 4 to 5 punchy back-and-forth lines totaling 40 to 50 spoken words per scene so all scenes combined hit 250-280 words). Each line is assigned to exactly one speaker from the cast. Lines are 3 to 25 words.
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
    min_sc, max_sc = (12, 20) if style == "kurzgesagt" else (6, 7)
    if not isinstance(scenes_in, list) or not min_sc <= len(scenes_in) <= max_sc:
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
            if word_count(narration) < 5:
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
                "scene": i + 1, "narration": narration, "headline": headline, "icon": icon, "svg_layers": str(sc.get("svg_layers") or "").strip(),
                "secondary_icons": secondary, "palette": palette, "motion": motion, "svg_layers": str(sc.get("svg_layers") or "").strip(), "svg_layers": str(sc.get("svg_layers") or "").strip(),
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
                resp = requests.post(url, headers=headers, json=body, timeout=180)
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
