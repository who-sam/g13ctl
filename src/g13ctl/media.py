"""Now-playing info and transport control via MPRIS (busctl / playerctl) and PipeWire."""

from __future__ import annotations

import asyncio
import json
import math
import shutil
import subprocess
import time
from dataclasses import dataclass, field

from .lcd.canvas import HEIGHT, WIDTH, Canvas, font, needs_complex_shaping, pango_wrap

MPRIS_PREFIX = "org.mpris.MediaPlayer2."
PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"

ICON_NOTE = [
    "..1111.",
    "..1..1.",
    "..1..1.",
    ".11..1.",
    "111.11.",
    ".1..11.",
]


@dataclass
class NowPlaying:
    player: str
    status: str            # Playing / Paused / Stopped
    title: str
    artist: str
    album: str = ""
    position_s: float = 0.0
    length_s: float = 0.0
    bus_name: str = ""
    sampled_at: float = field(default_factory=time.monotonic)

    def current_position(self, now: float | None = None) -> float:
        now = time.monotonic() if now is None else now
        pos = self.position_s
        if self.status == "Playing":
            pos += max(0.0, now - self.sampled_at)
        if self.length_s > 0:
            return max(0.0, min(self.length_s, pos))
        return max(0.0, pos)


#: transport dock buttons, left to right: (action, label shown while selected)
MEDIA_DOCK: list[tuple[str, str]] = [
    ("prev", "PREV"),
    ("toggle", "PLAY/PAUSE"),
    ("next", "NEXT"),
    ("vol_down", "VOL -"),
    ("vol_up", "VOL +"),
]


@dataclass
class MediaHUDState:
    selected_idx: int = 1  # index into MEDIA_DOCK (default: play/pause)
    last_hint: str = ""
    last_hint_until: float = 0.0

    def set_hint(self, text: str, now: float | None = None, duration: float = 1.2) -> None:
        now = time.monotonic() if now is None else now
        self.last_hint = text
        self.last_hint_until = now + duration

    def move(self, delta: int, now: float | None = None) -> None:
        """◄ / ►: move the dock selection (clamped, no wrap-around)."""
        self.selected_idx = max(0, min(len(MEDIA_DOCK) - 1, self.selected_idx + delta))
        self.set_hint(MEDIA_DOCK[self.selected_idx][1], now)

    def selected_action(self) -> str:
        return MEDIA_DOCK[self.selected_idx][0]


def _clean_player_name(raw_bus: str) -> str:
    short = raw_bus[len(MPRIS_PREFIX) :] if raw_bus.startswith(MPRIS_PREFIX) else raw_bus
    base = short.split(".")[0].replace("_", " ").strip()
    return base or "Media"


def _v(d):
    """Unwrap busctl's {"type":..,"data":..} variants."""
    while isinstance(d, dict) and "data" in d and "type" in d:
        d = d["data"]
    return d


async def _busctl(*args: str) -> dict | list | None:
    try:
        p = await asyncio.create_subprocess_exec(
            "busctl", "--user", "--json=short", *args,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        out, _ = await asyncio.wait_for(p.communicate(), 2.0)
    except (OSError, asyncio.TimeoutError):
        return None
    if p.returncode != 0 or not out:
        return None
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return None


async def players() -> list[str]:
    res = await _busctl("list")
    if not isinstance(res, list):
        return []
    return [e["name"] for e in res if str(e.get("name", "")).startswith(MPRIS_PREFIX)]


async def now_playing() -> NowPlaying | None:
    best: NowPlaying | None = None
    now = time.monotonic()
    for name in await players():
        status = _v(await _busctl("get-property", name, "/org/mpris/MediaPlayer2", PLAYER_IFACE, "PlaybackStatus"))
        meta = _v(await _busctl("get-property", name, "/org/mpris/MediaPlayer2", PLAYER_IFACE, "Metadata")) or {}
        pos = _v(await _busctl("get-property", name, "/org/mpris/MediaPlayer2", PLAYER_IFACE, "Position"))
        if not isinstance(meta, dict):
            meta = {}
        artist = _v(meta.get("xesam:artist")) or []
        album = str(_v(meta.get("xesam:album")) or "")
        np = NowPlaying(
            player=_clean_player_name(name),
            status=str(status or "Stopped"),
            title=str(_v(meta.get("xesam:title")) or ""),
            artist=", ".join(artist) if isinstance(artist, list) else str(artist),
            album=album,
            position_s=(pos or 0) / 1e6 if isinstance(pos, (int, float)) else 0.0,
            length_s=(_v(meta.get("mpris:length")) or 0) / 1e6,
            bus_name=name,
            sampled_at=now,
        )
        if np.status == "Playing":
            return np
        if best is None and (np.title or np.artist):
            best = np
    return best


def now_playing_sync() -> NowPlaying | None:
    """Fast synchronous MPRIS query for GUI Direct USB Mode."""
    try:
        return asyncio.run(now_playing())
    except Exception:
        return None


def control(action: str, bus_name: str = "") -> bool:
    """Execute a media transport or volume command ('toggle', 'next', 'prev', 'vol_up', 'vol_down')."""
    try:
        if action == "vol_up":
            if shutil.which("wpctl"):
                subprocess.Popen(
                    ["wpctl", "set-volume", "-l", "1.5", "@DEFAULT_AUDIO_SINK@", "5%+"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True
            if shutil.which("pactl"):
                subprocess.Popen(
                    ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "+5%"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True
        elif action == "vol_down":
            if shutil.which("wpctl"):
                subprocess.Popen(
                    ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True
            if shutil.which("pactl"):
                subprocess.Popen(
                    ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "-5%"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True

        method_map = {
            "toggle": "PlayPause",
            "play_pause": "PlayPause",
            "play": "Play",
            "pause": "Pause",
            "next": "Next",
            "prev": "Previous",
            "previous": "Previous",
        }
        mpris_method = method_map.get(action)
        if not mpris_method:
            return False

        if shutil.which("playerctl"):
            pctl_cmd = {
                "PlayPause": "play-pause",
                "Play": "play",
                "Pause": "pause",
                "Next": "next",
                "Previous": "previous",
            }[mpris_method]
            subprocess.Popen(
                ["playerctl", pctl_cmd],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True

        target = bus_name
        if not target:
            res = subprocess.run(
                ["busctl", "--user", "--json=short", "list"],
                capture_output=True,
                text=True,
                timeout=1.0,
            )
            if res.returncode == 0 and res.stdout:
                for entry in json.loads(res.stdout):
                    nm = str(entry.get("name", ""))
                    if nm.startswith(MPRIS_PREFIX):
                        target = nm
                        break
        if target:
            subprocess.Popen(
                ["busctl", "--user", "call", target, "/org/mpris/MediaPlayer2", PLAYER_IFACE, mpris_method],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
    except Exception:
        pass
    return False


def _draw_vinyl(c: Canvas, cx: int, cy: int, r: int, playing: bool, now: float) -> None:
    for deg in range(0, 360, 5):
        rad = math.radians(deg)
        c.set(int(round(cx + r * math.cos(rad))), int(round(cy + r * math.sin(rad))), 1)
    for deg in range(0, 360, 15):
        rad = math.radians(deg)
        c.set(int(round(cx + 3 * math.cos(rad))), int(round(cy + 3 * math.sin(rad))), 1)
    c.set(cx, cy, 0)
    base_angle = (now * 150.0) % 360.0 if playing else 35.0
    for offset in (0.0, 180.0):
        for d in range(-28, 29, 8):
            rad = math.radians(base_angle + offset + d)
            c.set(int(round(cx + 5.5 * math.cos(rad))), int(round(cy + 5.5 * math.sin(rad))), 1)


def _draw_eq(c: Canvas, x: int, y_bottom: int, bars: int, max_h: int, playing: bool, now: float) -> None:
    for i in range(bars):
        bx = x + i * 4
        if playing:
            wave = abs(math.sin(now * 6.2 + i * 1.15) * math.cos(now * 3.4 - i * 0.65))
            h = max(2, min(max_h, int(round(2 + (max_h - 1) * (wave ** 0.55)))))
        else:
            h = 2
        c.rect(bx, y_bottom - h + 1, 2, h, fill=True)


def _speaker(c: Canvas, x: int, y: int, v: int) -> None:
    """4x5 speaker glyph at (x, y)."""
    c.vline(x, y + 1, 3, v)
    c.vline(x + 1, y + 1, 3, v)
    c.vline(x + 2, y, 5, v)
    c.vline(x + 3, y, 5, v)


def _draw_transport_dock(c: Canvas, selected_idx: int, playing: bool) -> None:
    """5-button dock on y=35..42: [|<<] [>/||] [>>|] [vol-] [vol+]."""
    x0, pw, gap, y0, h = 29, 19, 2, 35, 8
    for idx in range(len(MEDIA_DOCK)):
        px = x0 + idx * (pw + gap)
        sel = idx == selected_idx
        fg = 0 if sel else 1
        if sel:
            c.rect(px, y0, pw, h, fill=True, v=1)
            for cx_, cy_ in ((px, y0), (px + pw - 1, y0), (px, y0 + h - 1), (px + pw - 1, y0 + h - 1)):
                c.set(cx_, cy_, 0)
        cx = px + pw // 2
        iy = y0 + 1
        if idx == 0:  # |<<
            ix = cx - 4
            c.vline(ix, iy, 5, fg)
            c.set(ix + 2, iy + 2, fg)
            c.vline(ix + 3, iy + 1, 3, fg)
            c.vline(ix + 4, iy, 5, fg)
            c.set(ix + 6, iy + 2, fg)
            c.vline(ix + 7, iy + 1, 3, fg)
            c.vline(ix + 8, iy, 5, fg)
        elif idx == 1:  # play or pause
            if playing:
                c.rect(cx - 3, iy, 2, 5, fill=True, v=fg)
                c.rect(cx + 1, iy, 2, 5, fill=True, v=fg)
            else:
                for dy in range(5):
                    for dx in range(3 - abs(dy - 2)):
                        c.set(cx - 1 + dx, iy + dy, fg)
        elif idx == 2:  # >>|
            ix = cx - 4
            c.vline(ix, iy, 5, fg)
            c.vline(ix + 1, iy + 1, 3, fg)
            c.set(ix + 2, iy + 2, fg)
            c.vline(ix + 4, iy, 5, fg)
            c.vline(ix + 5, iy + 1, 3, fg)
            c.set(ix + 6, iy + 2, fg)
            c.vline(ix + 8, iy, 5, fg)
        else:  # speaker + minus / plus
            ix = cx - 4
            _speaker(c, ix, iy, fg)
            c.hline(ix + 5, iy + 2, 3, fg)
            if idx == 4:
                c.vline(ix + 6, iy + 1, 3, fg)


def _fmt_mmss(sec: float) -> str:
    s = max(0, int(sec))
    return f"{s // 60}:{s % 60:02d}"


def render_media(
    c: Canvas,
    m: NowPlaying | None,
    hud: MediaHUDState,
    now: float,
    clock_str: str,
    marquee_fn,
    fit_fn,
) -> None:
    """Render the 160x43 Studio Now Playing HUD onto ``c``."""
    has_media = bool(m and (m.title or m.artist))
    playing = bool(m and m.status == "Playing")

    # 1. Top Header Bar (y = 0..8): Inverted Player Badge + 7-Bar Equalizer + Live Clock
    p_lbl = (m.player.upper()[:9] if (m and m.player) else "STANDBY")
    bw = 11 + font("5x8").text_width(p_lbl) + 3
    c.rect(0, 0, bw, 9, fill=True, v=1)
    for ry, row in enumerate(ICON_NOTE):
        for rx, bit in enumerate(row):
            if bit == "1":
                c.set(2 + rx, 1 + ry, 0)
    c.text(10, 0, p_lbl, "5x8", v=0)

    if now < hud.last_hint_until and hud.last_hint:
        c.text(bw + 4, 0, hud.last_hint, "5x8")
    else:
        _draw_eq(c, bw + 6, 7, 7, 7, playing, now)

    cw = font("5x8").text_width(clock_str)
    c.text(WIDTH - 1 - cw, 0, clock_str, "5x8")
    c.hline(0, 9, WIDTH, 1)

    # 2. Middle Showcase (y = 10..29): Spinning Vinyl Disc on left + Track & Artist on right
    _draw_vinyl(c, 11, 21, 8, playing, now)

    tx = 24
    tw_avail = WIDTH - tx - 2
    if not has_media:
        c.text(tx, 10, "No Active Media", "6x12")
        c.text(tx, 22, "Play Spotify / Browser / mpv", "5x8")
        pos_s, len_s = 0.0, 0.0
    else:
        assert m is not None
        raw_title = m.title or "(Untitled)"
        raw_artist = m.artist or m.player
        if m.album and m.album not in raw_artist:
            raw_artist = f"{raw_artist} - {m.album}"

        if needs_complex_shaping(raw_title, "6x12"):
            t_lines = pango_wrap(raw_title, tw_avail)
            c.pango_text(tx, 9, t_lines[0] if t_lines else raw_title, width=tw_avail)
        else:
            t_txt, off = marquee_fn(raw_title, tw_avail, "6x12", now, speed=26.0)
            sub = Canvas(tw_avail, 12)
            sub.text(off, 0, t_txt, "6x12")
            c.blit(sub, tx, 10)

        if needs_complex_shaping(raw_artist, "5x8"):
            a_lines = pango_wrap(raw_artist, tw_avail)
            c.pango_text(tx, 20, a_lines[0] if a_lines else raw_artist, width=tw_avail)
        else:
            a_txt, a_off = marquee_fn(raw_artist, tw_avail, "5x8", now, speed=20.0)
            sub_a = Canvas(tw_avail, 8)
            sub_a.text(a_off, 0, a_txt, "5x8")
            c.blit(sub_a, tx, 22)

        pos_s = m.current_position(now)
        len_s = max(0.0, m.length_s)

    # 3. Bottom Scrubber & Transport Bar (y = 31..42)
    bar_x, bar_w = 24, WIDTH - 26
    c.hline(bar_x, 32, bar_w, 1)
    if len_s > 0:
        frac = max(0.0, min(1.0, pos_s / len_s))
        fill_w = int(round(bar_w * frac))
        if fill_w > 0:
            c.rect(bar_x, 31, fill_w, 3, fill=True)
        kx = max(bar_x, min(bar_x + bar_w - 2, bar_x + fill_w - 1))
        c.rect(kx, 30, 3, 5, fill=True)
    elif playing:
        # Indeterminate live stream pulse
        pulse_x = bar_x + int(((math.sin(now * 2.5) + 1.0) * 0.5) * (bar_w - 12))
        c.rect(pulse_x, 31, 12, 3, fill=True)

    el_str = _fmt_mmss(pos_s)
    tot_str = _fmt_mmss(len_s) if len_s > 0 else ("LIVE" if playing else "0:00")
    c.text(1, 35, el_str, "5x8")
    _draw_transport_dock(c, hud.selected_idx, playing)
    tw_tot = font("5x8").text_width(tot_str)
    c.text(WIDTH - 1 - tw_tot, 35, tot_str, "5x8")
