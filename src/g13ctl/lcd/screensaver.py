"""Omarchy-inspired animated screensaver effects for the 160x43 G13 LCD.

Loads the Omarchy ASCII logo (/usr/share/omarchy/logo.txt) and icon
(/usr/share/omarchy/icon.txt) and cycles through ttfx-style effects:
  1. rain   — Matrix digital rain that reveals and dissolves the Omarchy logo
  2. scan   — Laser scanline beam with flying spark particles
  3. wave   — Sine-wave rippling Omarchy logo over a 3D parallax starfield
  4. swarm   — Particle swarm flying in from the screen edges to assemble the logo
  5. bounce  — DVD-style bouncing Omarchy geometric icon with motion trail
  6. samurai — Wind-swept ronin under a crescent moon & torii gate unleashing an Iaigiri katana slash
"""

from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

from .canvas import HEIGHT, WIDTH, Canvas
from .vagabond_data import load_vagabond_scenes

_FALLBACK_LOGO = [
    "                 ▄▄▄",
    " ▄█████▄    ▄███████████▄    ▄███████   ▄███████   ▄███████   ▄█   █▄    ▄█   █▄",
    "███   ███  ███   ███   ███  ███   ███  ███   ███  ███   ███  ███   ███  ███   ███",
    "███   ███  ███   ███   ███  ███   ███  ███   ███  ███   █▀   ███   ███  ███   ███",
    "███   ███  ███   ███   ███ ▄███▄▄▄███ ▄███▄▄▄██▀  ███       ▄███▄▄▄███▄ ███▄▄▄███",
    "███   ███  ███   ███   ███ ▀███▀▀▀███ ▀███▀▀▀▀    ███      ▀▀███▀▀▀███  ▀▀▀▀▀▀███",
    "███   ███  ███   ███   ███  ███   ███ ██████████  ███   █▄   ███   ███  ▄██   ███",
    "███   ███  ███   ███   ███  ███   ███  ███   ███  ███   ███  ███   ███  ███   ███",
    " ▀█████▀    ▀█   ███   █▀   ███   █▀   ███   ███  ███████▀   ███   █▀    ▀█████▀",
    "                                       ███   █▀",
]

EFFECTS = ("samurai", "musashi_field", "musashi_rain", "musashi_zen", "rain", "scan", "wave", "swarm", "bounce")
CYCLE_SECONDS = 10.0  # duration of each effect before advancing


def _hash(n: int) -> float:
    """Deterministic pseudo-random float in 0..1 from an integer seed."""
    n = (n ^ 61) ^ (n >> 16)
    n = n + (n << 3)
    n = n ^ (n >> 4)
    n = (n * 0x27D4EB2D) & 0xFFFFFFFF
    n = n ^ (n >> 15)
    return n / 0xFFFFFFFF


@lru_cache(maxsize=1)
def omarchy_logo() -> tuple[list[list[int]], list[tuple[int, int]]]:
    """Return (160x20 bitmap rows, list of lit (x, y) coordinates centered on 160x43)."""
    p = Path("/usr/share/omarchy/logo.txt")
    lines = p.read_text(errors="replace").splitlines() if p.exists() else _FALLBACK_LOGO
    rows: list[list[int]] = []
    for ln in lines[:10]:
        ln = ln.ljust(81)
        # Skip col 0 (leading space) and double horizontally: 80 * 2 = 160 px
        top: list[int] = []
        bot: list[int] = []
        for ch in ln[1:81]:
            t = 1 if ch in ("▀", "█") else 0
            b = 1 if ch in ("▄", "█") else 0
            top.extend((t, t))
            bot.extend((b, b))
        rows.append(top)
        rows.append(bot)
    y0 = (HEIGHT - len(rows)) // 2
    pts = [(x, y0 + ry) for ry, row in enumerate(rows) for x, v in enumerate(row) if v]
    return rows, pts


@lru_cache(maxsize=1)
def omarchy_icon() -> list[list[int]]:
    """Return a 27x26 bitmap of the Omarchy square icon."""
    p = Path("/usr/share/omarchy/icon.txt")
    if not p.exists():
        # Fallback geometric frame
        out = [[0] * 24 for _ in range(24)]
        for i in range(24):
            out[0][i] = out[23][i] = out[i][0] = out[i][23] = 1
        return out
    lines = p.read_text(errors="replace").splitlines()
    # icon.txt is 54 cols wide (2 chars per pixel) x 26 rows (2 rows per pixel) -> 27x13 or 27x26
    return [[1 if ln.ljust(54)[x * 2] == "█" else 0 for x in range(27)] for ln in lines[:26]]


def render_screensaver(c: Canvas, now: float, effect: str = "auto") -> None:
    if effect == "auto" or effect not in EFFECTS:
        idx = int(now / CYCLE_SECONDS) % len(EFFECTS)
        effect = EFFECTS[idx]
        phase = (now % CYCLE_SECONDS) / CYCLE_SECONDS
    else:
        phase = (now % CYCLE_SECONDS) / CYCLE_SECONDS

    if effect == "samurai":
        _draw_samurai(c, now, scene="cycle")
    elif effect == "musashi_field":
        _draw_samurai(c, now, scene="field")
    elif effect == "musashi_rain":
        _draw_samurai(c, now, scene="rain")
    elif effect == "musashi_zen":
        _draw_samurai(c, now, scene="zen")
    elif effect == "rain":
        _draw_rain(c, now, phase)
    elif effect == "scan":
        _draw_scan(c, now, phase)
    elif effect == "wave":
        _draw_wave(c, now, phase)
    elif effect == "swarm":
        _draw_swarm(c, now, phase)
    elif effect == "bounce":
        _draw_bounce(c, now)


def _draw_rain(c: Canvas, now: float, phase: float) -> None:
    """Matrix rain drops falling down columns and revealing the Omarchy logo."""
    rows, _pts = omarchy_logo()
    y0 = (HEIGHT - len(rows)) // 2

    # Background digital rain in every second column
    for x in range(0, WIDTH, 2):
        speed = 18.0 + _hash(x) * 22.0
        head = int((now * speed + _hash(x + 300) * 50.0) % (HEIGHT + 12)) - 6
        for tail in range(5):
            yy = head - tail
            if 0 <= yy < HEIGHT and (tail == 0 or (yy + x) % 2 == 0):
                c.set(x, yy, 1)

    # Reveal progress (0..0.25 assemble, 0.25..0.80 hold, 0.80..1.0 dissolve)
    if phase < 0.25:
        reveal = phase / 0.25
    elif phase < 0.80:
        reveal = 1.0
    else:
        reveal = 1.0 - (phase - 0.80) / 0.20

    for ry, row in enumerate(rows):
        yy = y0 + ry
        for x, bit in enumerate(row):
            if bit and _hash(x * 31 + ry * 17) <= reveal:
                # Carve a 1px halo so the logo pops cleanly out of the rain
                c.set(x, yy, 1)


def _draw_scan(c: Canvas, now: float, phase: float) -> None:
    """Laser scanline sweeping across the screen with sparks."""
    rows, _pts = omarchy_logo()
    y0 = (HEIGHT - len(rows)) // 2

    # Sweep left->right (0..0.45), hold (0.45..0.75), sweep right->left (0.75..1.0)
    if phase < 0.45:
        beam_x = int((phase / 0.45) * WIDTH)
        lit_cond = lambda x: x <= beam_x
    elif phase < 0.75:
        beam_x = -10
        lit_cond = lambda _x: True
    else:
        beam_x = int((1.0 - (phase - 0.75) / 0.25) * WIDTH)
        lit_cond = lambda x: x <= beam_x

    for ry, row in enumerate(rows):
        yy = y0 + ry
        for x, bit in enumerate(row):
            if bit and lit_cond(x):
                c.set(x, yy, 1)

    if 0 <= beam_x < WIDTH:
        c.vline(beam_x, 2, HEIGHT - 4, 1)
        # Sparks flying off the laser beam
        for i in range(18):
            sy = int(_hash(i * 97 + int(now * 40)) * (HEIGHT - 6)) + 3
            sx = beam_x + int((_hash(i * 53 + int(now * 40)) - 0.5) * 14)
            c.set(sx, sy, 1)


def _draw_wave(c: Canvas, now: float, _phase: float) -> None:
    """Sine-wave rippling Omarchy logo over a drifting starfield."""
    rows, _pts = omarchy_logo()
    y0 = (HEIGHT - len(rows)) // 2

    # Drifting background stars
    for i in range(28):
        speed = 6.0 + (i % 3) * 8.0
        sx = int((_hash(i * 19) * WIDTH + now * speed) % WIDTH)
        sy = int(_hash(i * 73) * HEIGHT)
        c.set(sx, sy, 1)

    for x in range(WIDTH):
        dy = round(math.sin(now * 4.2 + x * 0.08) * 3.5)
        for ry, row in enumerate(rows):
            if row[x]:
                c.set(x, y0 + ry + dy, 1)


def _draw_swarm(c: Canvas, _now: float, phase: float) -> None:
    """Particles fly in from around the screen and lock into the Omarchy logo."""
    _rows, pts = omarchy_logo()
    if phase < 0.35:
        t = 1.0 - (phase / 0.35)  # 1 -> 0 (converging)
        t = t * t
    elif phase < 0.75:
        t = 0.0                   # locked in place
    else:
        t = (phase - 0.75) / 0.25  # 0 -> 1 (exploding outward)
        t = t * t

    # Sample every second pixel during flight for clarity, all pixels when near locked
    step = 1 if t < 0.12 else 2
    for idx in range(0, len(pts), step):
        tx, ty = pts[idx]
        if t == 0.0:
            c.set(tx, ty, 1)
        else:
            ang = _hash(idx * 13) * 2.0 * math.pi
            dist = 25.0 + _hash(idx * 29) * 75.0
            px = round(tx + math.cos(ang) * dist * t)
            py = round(ty + math.sin(ang) * (dist * 0.45) * t)
            c.set(px, py, 1)


def _draw_bounce(c: Canvas, now: float) -> None:
    """Bouncing Omarchy geometric icon with a subtle particle trail."""
    bmp = omarchy_icon()
    ih = len(bmp)
    iw = len(bmp[0]) if ih else 0
    max_x = max(1, WIDTH - iw)
    max_y = max(1, HEIGHT - ih)

    def pos_at(t: float) -> tuple[int, int]:
        vx, vy = 34.0, 19.0
        rx = (t * vx) % (2 * max_x)
        ry = (t * vy) % (2 * max_y)
        x = int(rx if rx <= max_x else 2 * max_x - rx)
        y = int(ry if ry <= max_y else 2 * max_y - ry)
        return x, y

    # Motion trail
    for step in (3, 2, 1):
        tx, ty = pos_at(now - step * 0.08)
        c.rect(tx + 2, ty + 2, iw - 4, ih - 4, fill=False, v=1)

    x0, y0 = pos_at(now)
    for ry, row in enumerate(bmp):
        for rx, bit in enumerate(row):
            if bit:
                c.set(x0 + rx, y0 + ry, 1)


def _pingpong_frame(frames: list[list[int]], now: float, fps: float = 9.0) -> list[int]:
    """Select a frame index using a smooth ping-pong loop (0..N-1..1) so hair/cloth never jumps."""
    n = len(frames)
    period = max(1, 2 * n - 2)
    step = int(now * fps) % period
    idx = step if step < n else period - step
    return frames[idx]


def _draw_samurai(c: Canvas, now: float, scene: str = "cycle") -> None:
    """Authentic Miyamoto Musashi (Vagabond) live-wallpaper animation from ~/Videos."""
    field_frames, rain_frames, zen_frames = load_vagabond_scenes()

    if scene == "cycle":
        which = ("field", "rain", "zen")[int(now / 7.0) % 3]
    else:
        which = scene

    if which == "field":
        # Scene 1: Lonely Miyamoto Musashi in the Field (flowing hair, two swords, swaying reeds & leaves)
        base = _pingpong_frame(field_frames, now, fps=9.0)
        c.px[:] = base

        # 20 FPS swaying pampas grass reeds across the field
        for gx in list(range(3, 84, 4)) + list(range(122, 158, 5)):
            gh = 6 + int(_hash(gx * 13) * 10)
            sway = round(math.sin(now * 3.6 + gx * 0.11) * 3.0)
            for s in range(gh):
                xx = gx + (s * sway) // max(1, gh)
                yy = 42 - s
                c.set(xx, yy, 1)
                # Reed plume tip
                if s == gh - 1 and (gx % 8 == 3):
                    c.set(xx + (1 if sway >= 0 else -1), yy, 1)

        # Wind-blown leaves drifting right-to-left across the sky
        for i in range(12):
            speed = 18.0 + (i % 4) * 6.0
            lx = int(WIDTH - (now * speed + _hash(i * 47) * WIDTH) % WIDTH)
            ly = int(_hash(i * 89) * 28 + math.sin(now * 4.2 + i) * 2.5)
            if 0 <= ly < 32:
                c.set(lx, ly, 1)
                c.set(lx + 1, ly + (int(now * 8 + i) & 1), 1)

    elif which == "rain":
        # Scene 2: Miyamoto Musashi in the Rain (bowed head, flowing hair strands, katana hilt, diagonal storm rain)
        base = _pingpong_frame(rain_frames, now, fps=9.0)
        c.px[:] = base

        # 20 FPS diagonal falling rain streaks across the sky
        for i in range(28):
            speed = 46.0 + (i % 3) * 14.0
            dist = now * speed + _hash(i * 71) * 180.0
            rx = int((_hash(i * 31) * (WIDTH + 30) - dist * 0.45) % (WIDTH + 20)) - 10
            ry = int((dist * 0.9) % (HEIGHT + 8)) - 4
            for k in range(4):
                xx, yy = rx - k, ry + k
                if 0 <= xx < WIDTH and 0 <= yy < HEIGHT:
                    c.set(xx, yy, 1)

    else:
        # Scene 3: Miyamoto Musashi Meditating in the Rain (Zazen posture, pouring rain, expanding water ripples)
        base = _pingpong_frame(zen_frames, now, fps=8.0)
        c.px[:] = base

        # Pouring vertical rain streaks on left and right of Musashi
        for i in range(30):
            rx = int(_hash(i * 59) * WIDTH)
            if 50 < rx < 110:
                continue
            speed = 50.0 + (i % 4) * 12.0
            ry = int((now * speed + _hash(i * 97) * HEIGHT) % (HEIGHT - 3))
            for k in range(4):
                if ry + k < 39:
                    c.set(rx, ry + k, 1)

        # Expanding concentric water ripples at y=39..42
        phase = int(now * 10.0)
        for x in range(6, WIDTH - 6):
            if 48 <= x <= 112:
                continue
            dist = abs(x - 80)
            if (dist - phase) % 7 < 4:
                c.set(x, 40, 1)
            if (dist - phase + 3) % 9 < 5:
                c.set(x, 42, 1)
