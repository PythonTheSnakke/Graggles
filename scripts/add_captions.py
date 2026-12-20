#!/usr/bin/env python3
import os
from common import HEIGHT, OUTPUT_DIR, SCRIPT_PATH, VOICEOVER_PATH, WIDTH, fail, load_json, require_binary, run

ASS_PATH = OUTPUT_DIR / "captions.ass"
FINAL_CAP_PATH = OUTPUT_DIR / "final_short.mp4"

def fmt_time(sec):
    sec = max(0.0, sec)
    return f"{int(sec//3600)}:{int((sec%3600)//60):02d}:{sec%60:05.2f}"

def main():
    script = load_json(SCRIPT_PATH)
    style = script.get("style", "kurzgesagt")
    raw_video = OUTPUT_DIR / f"final_{style}.mp4"
    if not raw_video.exists():
        fail(f"Missing {raw_video}")
    require_binary("ffmpeg")

    from faster_whisper import WhisperModel
    model = WhisperModel(os.environ.get("WHISPER_MODEL", "base.en"), device="cpu", compute_type="int8")
    segments, _ = model.transcribe(str(VOICEOVER_PATH), word_timestamps=True)
    words = [
        {"word": w.word.strip(), "start": float(w.start), "end": float(w.end)}
        for s in segments for w in (s.words or []) if w.word.strip()
    ]
    if not words:
        fail("Whisper extracted zero words.")

    header = (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {WIDTH}\nPlayResY: {HEIGHT}\nWrapStyle: 2\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: Default,DejaVu Sans,84,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,8,3,2,60,60,260,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    events = []
    for i in range(0, len(words), 3):
        chunk = words[i:i+3]
        for ai, w in enumerate(chunk):
            st = w["start"]
            en = chunk[ai+1]["start"] if ai+1 < len(chunk) else max(st + 0.1, w["end"])
            toks = []
            for j, tok in enumerate(chunk):
                clean = tok["word"].upper().replace("{", "").replace("}", "")
                if j == ai:
                    toks.append(r"{\c&H0000E5FF&\fscx112\fscy112}" + clean + r"{\c&H00FFFFFF&\fscx100\fscy100}")
                else:
                    toks.append(clean)
            events.append(f"Dialogue: 0,{fmt_time(st)},{fmt_time(en)},Default,,0,0,0,,{' '.join(toks)}")

    ASS_PATH.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    ass_esc = str(ASS_PATH.resolve()).replace("\\", "/").replace(":", "\\:")
    run([
        "ffmpeg", "-y", "-loglevel", "error", "-i", str(raw_video),
        "-vf", f"ass='{ass_esc}'", "-c:v", "libx264", "-preset", "veryfast",
        "-crf", "19", "-c:a", "copy", "-movflags", "+faststart", str(FINAL_CAP_PATH)
    ], "burn captions")
    print(f"[captions] wrote {FINAL_CAP_PATH}", flush=True)

if __name__ == "__main__":
    main()
