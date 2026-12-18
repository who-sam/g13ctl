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
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        return None
    try:
        out, _ = await asyncio.wait_for(p.communicate(), 2.0)
    except asyncio.TimeoutError:
        out = None
    finally:
        if p.returncode is None:  # timed out / cancelled: don't leak a hung busctl
            try:
                p.kill()
            except ProcessLookupError:
                pass
    if out is None:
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
    return [e["name"] for e in res if isinstance(e, dict) and str(e.get("name", "")).startswith(MPRIS_PREFIX)]


def _num(v) -> float:
    v = _v(v)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0
    f = float(v)
    return f if math.isfinite(f) else 0.0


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
            artist=", ".join(str(_v(a)) for a in artist) if isinstance(artist, list) else str(artist),
            album=album,
            position_s=max(0.0, _num(pos) / 1e6),
            # some players send mpris:length as a string or double
            length_s=max(0.0, _num(meta.get("mpris:length")) / 1e6),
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


def _glyph(c: Canvas, x: int, y: int, rows: list[str], v: int = 1) -> None:
    for ry, row in enumerate(rows):
        for rx, ch in enumerate(row):
            if ch == "1":
                c.set(x + rx, y + ry, v)


# 5 px tall transport glyphs
_G_PREV = ["1...1", "1..11", "1.111", "1..11", "1...1"]
_G_NEXT = ["1...1", "11..1", "111.1", "11..1", "1...1"]
_G_PLAY = ["1..", "11.", "111", "11.", "1.."]
_G_PAUSE = ["11.11", "11.11", "11.11", "11.11", "11.11"]
_G_STOP = ["111", "111", "111"]
_G_VOL_DOWN = ["..1....", ".11....", "111.111", ".11....", "..1...."]
_G_VOL_UP = ["..1..1.", ".11..1.", "111.111", ".11..1.", "..1..1."]


def _draw_dock(c: Canvas, selected_idx: int, playing: bool, y0: int) -> None:
    """Five evenly spread transport buttons on one 7 px row; the selected one
    is a lit pill with its glyph cut out."""
    glyphs = [_G_PREV, _G_PAUSE if playing else _G_PLAY, _G_NEXT, _G_VOL_DOWN, _G_VOL_UP]
    cell = WIDTH // len(glyphs)
    for i, g in enumerate(glyphs):
        cx = i * cell + cell // 2
        gw = len(g[0])
        sel = i == selected_idx
        if sel:
            pw = 22
            c.rect(cx - pw // 2 + 1, y0, pw - 2, 7, fill=True)
            c.vline(cx - pw // 2, y0 + 1, 5, 1)
            c.vline(cx + pw // 2 - 1, y0 + 1, 5, 1)
        _glyph(c, cx - gw // 2, y0 + 1, g, 0 if sel else 1)


def _fmt_mmss(sec: float) -> str:
    s = max(0, int(sec))
    if s >= 3600:
        return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"
    return f"{s // 60}:{s % 60:02d}"


def _line(c: Canvas, y: int, text: str, fnt: str, now: float, marquee_fn, speed: float) -> None:
    """One full-width line of text: centred when it fits, scrolling when it
    doesn't, and shaped by Pango when the script needs it (Arabic etc.)."""
    if not text:
        return
    h = 12 if fnt == "6x12" else 8
    if needs_complex_shaping(text, fnt):
        lines = pango_wrap(text, WIDTH - 4)
        c.pango_text(2, y - 1, lines[0] if lines else text, width=WIDTH - 4, center=True,
                     font_desc="Noto Sans Arabic UI Bold " + ("8" if fnt == "6x12" else "7"))
        return
    if font(fnt).text_width(text) <= WIDTH - 4:
        c.text_center(y, text, fnt)
        return
    txt, off = marquee_fn(text, WIDTH - 4, fnt, now, speed=speed)
    sub = Canvas(WIDTH - 4, h)
    sub.text(off, 0, txt, fnt)
    c.blit(sub, 2, y)


def render_media(
    c: Canvas,
    m: NowPlaying | None,
    hud: MediaHUDState,
    now: float,
    clock_str: str,
    marquee_fn,
    fit_fn,
) -> None:
    """Render the 160x43 now-playing screen onto ``c``.

    y  0..8   badge (state glyph + player) | elapsed / length, or the last action
    y 11..22  title, 6x12, centred or scrolling
    y 24..31  artist (or album), 5x8
    y 33..34  progress
    y 36..42  transport dock: prev, play/pause, next, vol -, vol +
    """
    has_media = bool(m and (m.title or m.artist))
    playing = bool(m and m.status == "Playing")

    # header
    if m and m.player:
        name = m.player.upper()
    else:
        name = "NO PLAYER"
    name = fit_fn(name, 70, "5x8")
    bw = 12 + font("5x8").text_width(name) + 3
    c.rect(0, 0, bw, 9, fill=True)
    if playing:
        _glyph(c, 3, 2, _G_PLAY, 0)
    elif has_media:
        _glyph(c, 2, 2, ["11.11"] * 5, 0)
    else:
        _glyph(c, 3, 3, _G_STOP, 0)
    c.text(11, 0, name, "5x8", v=0)

    pos_s = m.current_position(now) if has_media and m else 0.0
    len_s = max(0.0, m.length_s) if has_media and m else 0.0
    if now < hud.last_hint_until and hud.last_hint:
        right = hud.last_hint
    elif has_media and len_s > 0:
        right = f"{_fmt_mmss(pos_s)}/{_fmt_mmss(len_s)}"
    elif has_media and playing:
        right = "LIVE"
    else:
        right = clock_str
    rw = font("5x8").text_width(right)
    if bw + 4 + rw > WIDTH:
        right = fit_fn(right, WIDTH - bw - 4, "5x8")
        rw = font("5x8").text_width(right)
    c.text(WIDTH - rw, 0, right, "5x8")
    c.hline(0, 9, WIDTH, 1)

    # title & artist
    if not has_media:
        c.text_center(11, "Nothing playing", "6x12")
        c.text_center(24, "Start music in any player", "5x8")
    else:
        assert m is not None
        title = m.title or "(untitled)"
        sub = m.artist or m.album
        if m.artist and m.album and m.album != m.title and m.album not in m.artist:
            both = f"{m.artist} - {m.album}"
            if font("5x8").text_width(both) <= WIDTH - 4 or needs_complex_shaping(both, "5x8"):
                sub = both
        _line(c, 11, title, "6x12", now, marquee_fn, 24.0)
        _line(c, 24, sub, "5x8", now, marquee_fn, 20.0)

    # progress: a dotted track, the played part solid
    for x in range(0, WIDTH, 2):
        c.set(x, 34, 1)
    if len_s > 0:
        fill = int(round(WIDTH * max(0.0, min(1.0, pos_s / len_s))))
        if fill > 0:
            c.rect(0, 33, fill, 2, fill=True)
    elif playing:
        # a stream with no length: a short block sweeping back and forth
        px = int(((math.sin(now * 2.2) + 1.0) * 0.5) * (WIDTH - 14))
        c.rect(px, 33, 14, 2, fill=True)

    _draw_dock(c, hud.selected_idx, playing, 36)
