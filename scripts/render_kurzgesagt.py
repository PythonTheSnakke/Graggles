#!/usr/bin/env python3
import math, os, random, subprocess, textwrap
from PIL import Image, ImageDraw, ImageFont
from common import HEIGHT, OUTPUT_DIR, PALETTES, SCRIPT_PATH, TIMING_PATH, VOICEOVER_PATH, WIDTH, fail, load_json, mux_clips, require_binary

FPS = int(os.environ.get("FPS", "30"))
SETTINGS_LIST = ["space", "lab", "city", "ocean", "sky", "brain_inside", "bedroom", "desert_island"]
EXPRESSIONS = ["shocked", "smug", "panicked", "thinking", "happy", "angry", "mindblown", "curious"]
PROPS = ["rocket", "clock_melting", "earth_vanishing", "explosion", "money_pile", "lightning", "magnifying_glass", "airplane", "virus", "black_hole", "atom", "lightbulb"]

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

def build_environment(setting, pal, seed):
    c1, c2 = hex_rgb(pal["bg1"]), hex_rgb(pal["bg2"])
    a1, a2, a3, light = hex_rgb(pal["a1"]), hex_rgb(pal["a2"]), hex_rgb(pal["a3"]), hex_rgb(pal["light"])
    W2, H2 = WIDTH + 180, HEIGHT + 180
    img = Image.new("RGB", (W2, H2))
    px = img.load()
    for y in range(H2):
        col = lerp_col(c1, c2, y / H2)
        for x in range(W2):
            px[x, y] = col
    d = ImageDraw.Draw(img, "RGBA")
    rng = random.Random(seed)
    for r in range(520, 40, -40):
        d.ellipse([W2//2 - r, 580 - r, W2//2 + r, 580 + r], fill=a2 + (8,))
    if setting == "space":
        for _ in range(90):
            sx, sy, sr = rng.randint(0, W2), rng.randint(0, H2), rng.randint(2, 6)
            d.ellipse([sx-sr, sy-sr, sx+sr, sy+sr], fill=light + (rng.randint(90, 230),))
        d.ellipse([140, 220, 420, 500], fill=a1 + (170,))
        d.arc([90, 310, 470, 410], 0, 360, fill=a3 + (210,), width=14)
    elif setting == "lab":
        for gx in range(0, W2, 90):
            d.line([gx, 0, gx, H2], fill=light + (22,), width=2)
        for gy in range(0, H2, 90):
            d.line([0, gy, W2, gy], fill=light + (22,), width=2)
        d.rectangle([0, 1280, W2, H2], fill=(15, 22, 38, 235))
        d.rectangle([0, 1270, W2, 1290], fill=a2 + (220,))
    elif setting == "city":
        for bx in range(40, W2 - 80, 130):
            bh = rng.randint(420, 860)
            by = 1320 - bh
            d.rectangle([bx, by, bx + 105, 1320], fill=(18, 24, 42, 230), outline=a2 + (90,), width=3)
            for wy in range(by + 30, 1280, 55):
                for wx in range(bx + 20, bx + 85, 35):
                    if rng.random() > 0.35:
                        d.rectangle([wx, wy, wx + 18, wy + 28], fill=a3 + (190,))
        d.rectangle([0, 1320, W2, H2], fill=(12, 16, 28, 255))
    elif setting == "ocean":
        for wy in range(520, H2, 140):
            pts = [(x, wy + int(math.sin(x * 0.015 + wy) * 28)) for x in range(0, W2 + 40, 40)] + [(W2, H2), (0, H2)]
            d.polygon(pts, fill=a2 + (38,))
    elif setting == "sky":
        for _ in range(9):
            cx0, cy0 = rng.randint(80, W2 - 200), rng.randint(180, 1150)
            for dx, dy, cr in [(0, 0, 65), (55, -15, 75), (115, 5, 60), (50, 25, 65)]:
                d.ellipse([cx0+dx-cr, cy0+dy-cr, cx0+dx+cr, cy0+dy+cr], fill=light + (55,))
    elif setting == "brain_inside":
        for _ in range(28):
            x1, y1 = rng.randint(60, W2-60), rng.randint(120, 1400)
            x2, y2 = x1 + rng.randint(-260, 260), y1 + rng.randint(-260, 260)
            d.line([x1, y1, x2, y2], fill=a1 + (110,), width=5)
            d.ellipse([x1-14, y1-14, x1+14, y1+14], fill=a3 + (210,))
    elif setting == "bedroom":
        d.rectangle([160, 240, 520, 660], fill=(25, 35, 70, 255), outline=light + (180,), width=10)
        d.ellipse([360, 300, 450, 390], fill=a3 + (230,))
        d.rectangle([0, 1300, W2, H2], fill=(32, 24, 48, 255))
    else:
        d.ellipse([W2//2 - 140, 260, W2//2 + 140, 540], fill=a3 + (210,))
        d.rectangle([0, 1140, W2, 1340], fill=a2 + (190,))
        d.pieslice([140, 1220, W2 - 140, 1520], 180, 360, fill=(242, 193, 78, 255))
    return img

def draw_prop(d, prop, px, py, t, e, a1, a2, a3, light):
    y = py + int(math.sin(t * 3.2) * 14)
    s = max(0.05, e)
    if prop == "rocket":
        d.polygon([(px, y - int(130*s)), (px - int(48*s), y + int(40*s)), (px + int(48*s), y + int(40*s))], fill=light)
        d.polygon([(px, y - int(130*s)), (px - int(26*s), y - int(55*s)), (px + int(26*s), y - int(55*s))], fill=a1)
        flame = int((45 + 25 * abs(math.sin(t * 18))) * s)
        d.polygon([(px - int(22*s), y + int(42*s)), (px + int(22*s), y + int(42*s)), (px, y + int(42*s) + flame)], fill=a3)
        d.ellipse([px - int(20*s), y - int(25*s), px + int(20*s), y + int(15*s)], fill=a2)
    elif prop == "clock_melting":
        r = int(105 * s)
        d.ellipse([px - r, y - r, px + r, y + r], fill=light, outline=a1, width=12)
        ang = t * 4.5
        d.line([px, y, px + int(r*0.65*math.cos(ang)), y + int(r*0.65*math.sin(ang))], fill=a1, width=8)
    elif prop == "earth_vanishing":
        r = int(110 * s)
        d.ellipse([px - r, y - r, px + r, y + r], fill=a2, outline=light, width=6)
        d.pieslice([px - int(r*0.7), y - int(r*0.6), px + int(r*0.2), y + int(r*0.3)], 20, 160, fill=a3)
    elif prop == "explosion":
        pts = [(px + int(((135 if i % 2 == 0 else 65) * s * (0.9 + 0.15 * math.sin(t * 12 + i))) * math.cos(i * math.pi / 8 + t)), y + int(((135 if i % 2 == 0 else 65) * s) * math.sin(i * math.pi / 8 + t))) for i in range(16)]
        d.polygon(pts, fill=a3, outline=a1)
    elif prop == "money_pile":
        for row in range(3):
            w_b, h_b = int(150 * s), int(38 * s)
            by = y + int((40 - row * 44) * s)
            d.rounded_rectangle([px - w_b//2, by - h_b//2, px + w_b//2, by + h_b//2], radius=10, fill=a3, outline=light, width=4)
    elif prop == "lightning":
        d.polygon([(px + int(20*s), y - int(125*s)), (px - int(55*s), y + int(10*s)), (px - int(5*s), y + int(10*s)), (px - int(30*s), y + int(125*s)), (px + int(60*s), y - int(10*s)), (px + int(8*s), y - int(10*s))], fill=a3, outline=light)
    elif prop == "magnifying_glass":
        r = int(85 * s)
        d.line([px + int(55*s), y + int(55*s), px + int(135*s), y + int(135*s)], fill=a1, width=22)
        d.ellipse([px - r, y - r, px + r, y + r], fill=a2 + (90,), outline=light, width=14)
    elif prop == "airplane":
        d.ellipse([px - int(130*s), y - int(28*s), px + int(130*s), y + int(28*s)], fill=light)
        d.polygon([(px - int(20*s), y), (px - int(70*s), y - int(95*s)), (px + int(25*s), y)], fill=a2)
        d.polygon([(px - int(20*s), y), (px - int(70*s), y + int(95*s)), (px + int(25*s), y)], fill=a2)
    elif prop == "virus":
        r = int(85 * s)
        for i in range(10):
            ang = i * math.pi / 5 + t * 0.8
            sx, sy = px + int((r + 36*s)*math.cos(ang)), y + int((r + 36*s)*math.sin(ang))
            d.line([px, y, sx, sy], fill=a1, width=8)
            d.ellipse([sx - int(14*s), sy - int(14*s), sx + int(14*s), sy + int(14*s)], fill=a3)
        d.ellipse([px - r, y - r, px + r, y + r], fill=a1)
    elif prop == "black_hole":
        r = int(95 * s)
        d.ellipse([px - int(170*s), y - int(45*s), px + int(170*s), y + int(45*s)], outline=a3, width=16)
        d.ellipse([px - r, y - r, px + r, y + r], fill=(5, 5, 12), outline=a1, width=8)
    elif prop == "atom":
        r1, r2 = int(130*s), int(48*s)
        d.ellipse([px - r1, y - r2, px + r1, y + r2], outline=a2, width=6)
        d.ellipse([px - int(28*s), y - int(28*s), px + int(28*s), y + int(28*s)], fill=a3)
    else:
        r = int(85 * s)
        d.ellipse([px - r, y - r - int(20*s), px + r, y + r - int(20*s)], fill=a3, outline=light, width=6)
        d.rounded_rectangle([px - int(42*s), y + int(55*s), px + int(42*s), y + int(105*s)], radius=12, fill=light)

def draw_character(d, cx, cy, expr, t, talking, a1, a2, a3, light):
    d.ellipse([cx - 170, cy + 275, cx + 170, cy + 325], fill=(0, 0, 0, 125))
    by = cy + int(math.sin(t * 4.0) * 10)
    d.pieslice([cx - 165, by + 40, cx + 165, by + 350], 180, 360, fill=a2, outline=light, width=6)
    flap = int(math.sin(t * 7.0) * 28) if expr in ("shocked", "panicked", "mindblown", "happy") else int(math.sin(t * 2.5) * 10)
    d.polygon([(cx - 150, by + 130), (cx - 245, by + 190 - flap), (cx - 165, by + 245)], fill=a1, outline=light)
    d.polygon([(cx + 150, by + 130), (cx + 245, by + 190 - flap), (cx + 165, by + 245)], fill=a1, outline=light)

    hr = 135
    d.ellipse([cx - hr, by - 175, cx + hr, by + 95], fill=a1, outline=light, width=7)
    d.polygon([(cx - 25, by - 172), (cx, by - 225), (cx + 22, by - 172)], fill=a3)
    d.polygon([(cx + 12, by - 168), (cx + 42, by - 210), (cx + 52, by - 160)], fill=a3)

    blink = (t % 3.2) > 3.08
    eye_y = by - 55
    for side in (-1, 1):
        ex = cx + side * 52
        if blink:
            d.line([ex - 26, eye_y, ex + 26, eye_y], fill=(20, 24, 40), width=8)
        else:
            er = 34 if expr in ("shocked", "panicked", "mindblown") else 28
            d.ellipse([ex - er, eye_y - er, ex + er, eye_y + er], fill=light)
            px_off = int(math.sin(t * 1.7) * 7) if expr == "curious" else (8 if side == -1 else -8)
            pr = 11 if expr in ("shocked", "panicked") else 15
            d.ellipse([ex - pr + px_off, eye_y - pr, ex + pr + px_off, eye_y + pr], fill=(18, 22, 36))
            d.ellipse([ex - 6 + px_off, eye_y - 10, ex + 2 + px_off, eye_y - 2], fill=light)

        if expr in ("angry", "smug"):
            d.line([ex - 30, eye_y - 42 - side * 10, ex + 30, eye_y - 42 + side * 10], fill=(20, 24, 40), width=10)
        elif expr in ("shocked", "panicked", "mindblown"):
            d.arc([ex - 32, eye_y - 64, ex + 32, eye_y - 30], 190, 350, fill=(20, 24, 40), width=9)
        elif expr in ("thinking", "curious"):
            lift = -14 if side == 1 else 0
            d.line([ex - 28, eye_y - 44 + lift, ex + 28, eye_y - 44 + lift], fill=(20, 24, 40), width=9)

    mouth_open = int(8 + 22 * abs(math.sin(t * 15.0))) if talking else 4
    my = by + 12
    d.polygon([(cx - 42, my), (cx + 42, my), (cx, my - 26)], fill=a3, outline=(20, 24, 40))
    d.polygon([(cx - 34, my), (cx + 34, my), (cx, my + 14 + mouth_open)], fill=(230, 120, 40), outline=(20, 24, 40))
    if mouth_open > 14:
        d.ellipse([cx - 18, my + 2, cx + 18, my + mouth_open + 6], fill=(120, 20, 45))

def render_scene(scene, idx, total_scenes, dur, out_path):
    pal = PALETTES[scene["palette"]]
    a1, a2, a3, light = hex_rgb(pal["a1"]), hex_rgb(pal["a2"]), hex_rgb(pal["a3"]), hex_rgb(pal["light"])
    setting = scene.get("setting") if scene.get("setting") in SETTINGS_LIST else SETTINGS_LIST[idx % len(SETTINGS_LIST)]
    expr = scene.get("expression") if scene.get("expression") in EXPRESSIONS else EXPRESSIONS[idx % len(EXPRESSIONS)]
    prop = scene.get("prop") if scene.get("prop") in PROPS else PROPS[idx % len(PROPS)]

    env_img = build_environment(setting, pal, idx * 911 + 7)
    f_head = load_font(78)
    f_badge = load_font(32)
    headline_lines = textwrap.wrap(scene.get("headline", "DID YOU KNOW").upper(), width=16)[:2]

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
        pop = min(1.0, t / 0.32)
        e = 1 - (1 - pop) ** 3

        zoom = 1.0 + 0.12 * (p if idx % 2 == 0 else (1.0 - p))
        pan_x = int(90 + math.sin(p * math.pi) * 65 * (1 if idx % 2 == 0 else -1))
        pan_y = int(90 + p * 45)
        cw, ch = int(WIDTH / zoom), int(HEIGHT / zoom)
        frame = env_img.crop((pan_x, pan_y, pan_x + cw, pan_y + ch)).resize((WIDTH, HEIGHT), Image.Resampling.BILINEAR)
        draw = ImageDraw.Draw(frame, "RGBA")

        prog = (idx + p) / max(1, total_scenes)
        draw.rectangle([60, 62, WIDTH - 60, 76], fill=(255, 255, 255, 40))
        draw.rectangle([60, 62, 60 + int((WIDTH - 120) * prog), 76], fill=a3 + (235,))

        char_x = 390 if idx % 2 == 0 else 690
        prop_x = 770 if idx % 2 == 0 else 310
        draw_prop(draw, prop, prop_x, 580, t, e, a1, a2, a3, light)
        draw_character(draw, char_x, 760, expr, t, t < (dur - 0.18), a1, a2, a3, light)

        y_off = int((1 - e) * 35)
        draw.rounded_rectangle([WIDTH//2 - 120, 125, WIDTH//2 + 120, 176], radius=22, fill=a1 + (235,))
        draw.text((WIDTH//2, 150), f"SCENE {idx + 1}/{total_scenes}", font=f_badge, fill=light, anchor="mm")
        for li, line in enumerate(headline_lines):
            yy = 245 + li * 86 + y_off
            draw.text((WIDTH//2 + 4, yy + 4), line, font=f_head, fill=(0, 0, 0, 180), anchor="mm")
            draw.text((WIDTH//2, yy), line, font=f_head, fill=light, anchor="mm")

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
        print(f"[scene] rendering {i + 1}/{len(scenes)} ({dur:.1f}s)", flush=True)
        render_scene(sc, i, len(scenes), dur, out)
        clips.append(out)
    mux_clips(clips, VOICEOVER_PATH, OUTPUT_DIR / "final_kurzgesagt.mp4")

if __name__ == "__main__":
    main()
