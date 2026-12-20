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
