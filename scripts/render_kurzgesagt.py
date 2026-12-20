#!/usr/bin/env python3
import math, os, random, subprocess, textwrap
from PIL import Image, ImageDraw, ImageFont
from common import HEIGHT, OUTPUT_DIR, PALETTES, SCRIPT_PATH, TIMING_PATH, VOICEOVER_PATH, WIDTH, fail, load_json, mux_clips, require_binary

FPS = int(os.environ.get("FPS", "30"))

def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))

def lerp_col(c1, c2, t):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))

def load_font(size):
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()

def make_bg(c1, c2):
    img = Image.new("RGB", (WIDTH, HEIGHT))
    px = img.load()
    for y in range(HEIGHT):
        col = lerp_col(c1, c2, y / HEIGHT)
        for x in range(WIDTH):
            px[x, y] = col
    return img

def render_scene(scene, idx, total_scenes, dur, out_path):
    pal = PALETTES[scene["palette"]]
    c1, c2 = hex_rgb(pal["bg1"]), hex_rgb(pal["bg2"])
    a1, a2, a3, light = hex_rgb(pal["a1"]), hex_rgb(pal["a2"]), hex_rgb(pal["a3"]), hex_rgb(pal["light"])
    base_bg = make_bg(c1, c2)
    f_big = load_font(86)
    f_sub = load_font(44)
    f_tag = load_font(34)

    rng = random.Random(idx * 997 + 17)
    dots = [(rng.randint(40, WIDTH-40), rng.randint(80, HEIGHT-80), rng.randint(4, 14), rng.uniform(0, 6.28), rng.choice([a1, a2, a3, light])) for _ in range(28)]
    headline_lines = textwrap.wrap(scene.get("headline", "DID YOU KNOW").upper(), width=15)[:3]
    narration_lines = textwrap.wrap(scene.get("narration", ""), width=30)[:4]

    n_frames = max(1, round(dur * FPS))
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{WIDTH}x{HEIGHT}", "-pix_fmt", "rgb24", "-r", str(FPS), "-i", "-",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out_path)
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    for f in range(n_frames):
        t = f / FPS
        p = f / max(1, n_frames - 1)
        pop = min(1.0, t / 0.28)
        pop_ease = 1 - (1 - pop) ** 3

        frame = base_bg.copy()
        draw = ImageDraw.Draw(frame, "RGBA")

        # Top progress bar
        prog = (idx + p) / max(1, total_scenes)
        draw.rectangle([60, 64, WIDTH - 60, 78], fill=(255, 255, 255, 35))
        draw.rectangle([60, 64, 60 + int((WIDTH - 120) * prog), 78], fill=a3 + (230,))

        # Floating ambient particles
        for dx, dy, dr, ph, dc in dots:
            ox = int(dx + math.sin(t * 1.4 + ph) * 22)
            oy = int(dy + math.cos(t * 1.1 + ph) * 22)
            draw.ellipse([ox - dr, oy - dr, ox + dr, oy + dr], fill=dc + (75,))

        # Central dynamic geometric motion graphic
        cx, cy = WIDTH // 2, 660
        for ring_i, rad in enumerate([270, 200, 130]):
            r_anim = int(rad * pop_ease + math.sin(t * 2.5 + ring_i) * 10)
            col_ring = [a1, a2, a3][ring_i]
            draw.ellipse([cx - r_anim, cy - r_anim, cx + r_anim, cy + r_anim], outline=col_ring + (110,), width=6)

        # Orbiting nodes
        for k in range(4):
            ang = t * (1.4 + 0.3 * k) + k * (math.pi / 2)
            ox = int(cx + math.cos(ang) * 200 * pop_ease)
            oy = int(cy + math.sin(ang) * 200 * pop_ease)
            col_n = [a1, a2, a3, light][k]
            draw.ellipse([ox - 18, oy - 18, ox + 18, oy + 18], fill=col_n + (240,))

        # Beat badge
        badge = f"FACT #{idx + 1}"
        draw.rounded_rectangle([WIDTH//2 - 110, 990, WIDTH//2 + 110, 1046], radius=24, fill=a1 + (230,))
        draw.text((WIDTH//2, 1018), badge, font=f_tag, fill=light, anchor="mm")

        # Bold kinetic headline
        y_off = int((1 - pop_ease) * 45)
        for li, line in enumerate(headline_lines):
            yy = 1130 + li * 98 + y_off
            draw.text((WIDTH//2 + 4, yy + 4), line, font=f_big, fill=(0, 0, 0, 160), anchor="mm")
            draw.text((WIDTH//2, yy), line, font=f_big, fill=light, anchor="mm")

        # Dynamic narration card
        card_y = 1430 + y_off
        draw.rounded_rectangle([70, card_y - 30, WIDTH - 70, card_y + 230], radius=32, fill=(10, 12, 24, 175), outline=a2 + (140,), width=3)
        for ni, nline in enumerate(narration_lines):
            draw.text((WIDTH//2, card_y + 25 + ni * 52), nline, font=f_sub, fill=(240, 244, 255), anchor="mm")

        # Animated audio visualizer bars at bottom
        for bi in range(18):
            bh = int(18 + 52 * abs(math.sin(t * 7.5 + bi * 0.65)) * pop_ease)
            bx = 180 + bi * 40
            draw.rounded_rectangle([bx, 1820 - bh, bx + 22, 1820], radius=8, fill=a3 + (210,))

        proc.stdin.write(frame.tobytes())

    proc.stdin.close()
    if proc.wait() != 0:
        fail(f"FFmpeg failed on scene {idx + 1}")

def main():
    script = load_json(SCRIPT_PATH)
    timing = load_json(TIMING_PATH)
    scenes, timed = script["scenes"], timing["scenes"]
    require_binary("ffmpeg")
    clip_dir = OUTPUT_DIR / "clips_kurzgesagt"
    clip_dir.mkdir(parents=True, exist_ok=True)
    clips = []
    for i, (sc, tm) in enumerate(zip(scenes, timed)):
        dur = max(0.5, tm["end"] - tm["start"])
        out = clip_dir / f"scene_{i + 1:02d}.mp4"
        print(f"[motion] rendering beat {i + 1}/{len(scenes)} ({dur:.1f}s)", flush=True)
        render_scene(sc, i, len(scenes), dur, out)
        clips.append(out)
    mux_clips(clips, VOICEOVER_PATH, OUTPUT_DIR / "final_kurzgesagt.mp4")

if __name__ == "__main__":
    main()
