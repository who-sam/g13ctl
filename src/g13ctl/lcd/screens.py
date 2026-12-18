"""LCD screens and overlays.

Base screens: stats, clock, media, profile, pomodoro, prayers, screensaver.
Stick navigation (``navigate``) works the same on every screen — see ``lcd.nav``.
Overlays (drawn instead of the base screen while active, highest first):
  recording status  >  toast (profile switch etc.)  >  notification
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field

from ..config import SCREENS
from ..media import MEDIA_DOCK, MediaHUDState, NowPlaying, control as media_control, render_media
from ..notifications import Notification
from ..stats import Snapshot, human_rate
from .canvas import HEIGHT, WIDTH, Canvas, font, needs_complex_shaping, pango_wrap, wrap
from .pomodoro import PomodoroState, render_pomodoro
from .prayers import PrayerState, detect_default_city, render_prayers
from .screensaver import render_screensaver

ARROW_DOWN = ["11111", ".111.", "..1.."]
ARROW_UP = ["..1..", ".111.", "11111"]
PLAY = ["1...", "11..", "111.", "11..", "1..."]
PAUSE = ["11.11", "11.11", "11.11", "11.11", "11.11"]

ICON_BELL = [
    "...1...",
    "..111..",
    ".11111.",
    ".11111.",
    "1111111",
    "...1...",
]
ICON_CHAT = [
    ".11111.",
    "1111111",
    "1.1.1.1",
    "1111111",
    ".1111..",
    ".1.....",
]
ICON_MUSIC = [
    "..11111",
    "..1...1",
    "..1...1",
    "111.111",
    "111.111",
    ".......",
]
ICON_ALERT = [
    "...1...",
    "..111..",
    ".11.11.",
    ".11.11.",
    "1111111",
    "...1...",
]
ICON_VOL = [
    "...1..1",
    ".111.1.",
    "1111..1",
    "1111.1.",
    ".111..1",
    "...1...",
]


def _notif_icon(n: Notification) -> list[str]:
    if n.critical:
        return ICON_ALERT
    if n.progress is not None:
        return ICON_VOL
    key = f"{n.app} {n.icon_name}".lower()
    if any(
        k in key
        for k in (
            "telegram", "discord", "signal", "whatsapp", "slack", "chat", "element", "matrix",
            "تيليجرام", "واتساب", "ديسكورد", "رسائل",
        )
    ):
        return ICON_CHAT
    if any(k in key for k in ("spotify", "music", "mpv", "vlc", "player", "audio")):
        return ICON_MUSIC
    return ICON_BELL


def icon(c: Canvas, x: int, y: int, rows: list[str], v: int = 1) -> None:
    for ry, row in enumerate(rows):
        for rx, ch in enumerate(row):
            if ch == "1":
                c.set(x + rx, y + ry, v)


def fmt_time(s: float) -> str:
    s = max(0, int(s))
    return f"{s // 60}:{s % 60:02d}"


def fmt_clock(wall: time.struct_time, clock_12h: bool = True, seconds: bool = False) -> str:
    h, m, s = wall.tm_hour, wall.tm_min, wall.tm_sec
    if clock_12h:
        ampm = "AM" if h < 12 else "PM"
        h12 = h % 12 or 12
        return f"{h12:02d}:{m:02d}:{s:02d} {ampm}" if seconds else f"{h12:02d}:{m:02d} {ampm}"
    return f"{h:02d}:{m:02d}:{s:02d}" if seconds else f"{h:02d}:{m:02d}"


def fit(text: str, max_px: int, fnt: str = "5x8") -> str:
    """Truncate with '..' to fit a pixel width."""
    f = font(fnt)
    if f.text_width(text) <= max_px:
        return text
    while text and f.text_width(text + "..") > max_px:
        text = text[:-1]
    return text + ".."


def marquee(text: str, max_px: int, fnt: str, t: float, speed: float = 25.0) -> tuple[str, int]:
    """Return (text, x_offset) for scrolling long text; pauses at both ends."""
    f = font(fnt)
    tw = f.text_width(text)
    if tw <= max_px:
        return text, 0
    travel = tw - max_px
    period = travel / speed + 3.0  # 1.5 s pause at each end
    ph = t % (2 * period)
    if ph > period:
        ph = 2 * period - ph
    off = int(max(0.0, min(travel, (ph - 1.5) * speed)))
    return text, -off


@dataclass
class ProfileInfo:
    name: str = "default"
    slot: int | None = 0
    slots: list[str | None] = field(default_factory=list)   # M1..M3 (None = empty)
    stick_mode: str = "lcd"
    auto: bool = False   # switched by Hyprland window match


@dataclass
class Toast:
    title: str
    line: str = ""
    until: float = 0.0


#: screens that react to ◄ / ► and click (the rest only react to ▲ / ▼)
INTERACTIVE_SCREENS = ("media", "pomodoro", "prayers", "profile")

STICK_MODE_SHORT = {"lcd": "LCD NAV", "mouse": "MOUSE", "wasd": "WASD", "arrows": "ARROWS", "none": "OFF"}

MEDIA_HINTS = {
    "toggle": "PLAY/PAUSE",
    "play_pause": "PLAY/PAUSE",
    "play": "PLAY",
    "pause": "PAUSE",
    "next": "NEXT >>|",
    "prev": "|<< PREV",
    "vol_up": "VOL +5%",
    "vol_down": "VOL -5%",
}


class ScreenManager:
    def __init__(
        self,
        screen: str = "stats",
        notif_timeout: float = 6.0,
        clock_12h: bool = True,
        screensaver_effect: str = "auto",
        prayer_city: str = "",
        rotation: list[str] | None = None,
    ):
        self.screen = screen if screen in SCREENS else "stats"
        self.rotation: list[str] = [s for s in (rotation or SCREENS) if s in SCREENS] or list(SCREENS)
        self.notif_timeout = notif_timeout
        self.clock_12h = clock_12h
        self.screensaver_effect = screensaver_effect
        self.stats: Snapshot | None = None
        self.media: NowPlaying | None = None
        self.media_hud = MediaHUDState()
        self.profile = ProfileInfo()
        self.profile_sel: int | None = None   # M-slot highlighted on the profile screen
        self.pomodoro = PomodoroState()
        self.prayers = PrayerState(city=prayer_city or detect_default_city())
        self.notifications: deque[Notification] = deque(maxlen=20)
        self._notif_shown_at: float | None = None
        self.toast: Toast | None = None
        self.recording: tuple[str, str] | None = None   # (title, line)

    @property
    def needs_fast_refresh(self) -> bool:
        """Return True when the active screen or overlay benefits from 20 FPS updates."""
        return (
            self.screen in ("screensaver", "media", "pomodoro")
            or bool(self.notifications)
            or (self.toast is not None)
        )

    # -- stick navigation (one grammar for every screen) ---------------------
    def overlay_visible(self, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        return bool(
            self.recording
            or (self.toast and now < self.toast.until)
            or self._current_notification(now)
        )

    def navigate(self, ev: str, now: float | None = None) -> tuple | None:
        """Apply a stick navigation event (see ``lcd.nav``).

        Returns a side effect the daemon must carry out, or None:
          ("media", action, handled)   a media command was sent
          ("profile", name)            the user picked a profile on the profile screen
        """
        now = time.monotonic() if now is None else now
        if self.recording:
            return None
        # an overlay on top eats the event and goes away
        if self.toast and now < self.toast.until:
            self.toast = None
            return None
        if self._current_notification(now):
            self.dismiss()
            return None

        if ev in ("up", "down"):
            self.set_screen("prev" if ev == "up" else "next")
            return None
        if ev not in ("left", "right", "click"):
            return None
        delta = -1 if ev == "left" else 1

        if self.screen == "media":
            if ev == "click":
                res = self.media_action(self.media_hud.selected_action(), now=now)
                return ("media", res["executed"], res["handled"])
            self.media_hud.move(delta, now)
        elif self.screen == "pomodoro":
            if ev == "click":
                self.pomodoro.activate(now)
            else:
                self.pomodoro.move(delta, now)
        elif self.screen == "prayers":
            if ev == "click":
                self.prayers.activate(now)
            else:
                self.prayers.move(delta, now)
        elif self.screen == "profile":
            return self._profile_nav(ev, delta)
        return None

    def _profile_nav(self, ev: str, delta: int) -> tuple | None:
        slots = self.profile.slots[:3]
        filled = [i for i, s in enumerate(slots) if s]
        if not filled:
            return None
        cur = self.profile_sel if self.profile_sel in filled else (
            self.profile.slot if self.profile.slot in filled else filled[0]
        )
        if ev == "click":
            self.profile_sel = None
            name = slots[cur]
            return ("profile", name) if name and name != self.profile.name else None
        pos = max(0, min(len(filled) - 1, filled.index(cur) + delta))
        self.profile_sel = filled[pos]
        return None

    # -- direct commands (CLI / GUI / IPC) ------------------------------------
    def pomodoro_action(self, action: str, now: float | None = None) -> dict[str, object]:
        now = time.monotonic() if now is None else now
        p = self.pomodoro
        if action == "toggle":
            p.toggle(now)
        elif action == "start":
            p.start(now)
        elif action == "pause":
            p.pause(now)
        elif action == "reset":
            p.reset(now)
        elif action == "skip":
            p.skip(now)
        elif action == "prev":
            p.prev_phase(now)
        elif action == "preset":
            p.cycle_preset(now)
        elif action.startswith("set:"):
            try:
                p.set_duration_minutes(int(action.split(":", 1)[1]), now)
            except ValueError:
                pass
        elif action.startswith("+") or action.startswith("-"):
            try:
                p.adjust_minutes(int(action), now)
            except ValueError:
                pass
        return {
            "phase": p.phase,
            "running": p.running,
            "remaining": p.remaining(now),
            "completed": p.completed_focus,
            "selected_idx": p.selected_idx,
        }

    def prayer_action(self, action: str, now: float | None = None) -> dict[str, object]:
        now = time.monotonic() if now is None else now
        if action in ("left", "prev"):
            self.prayers.move(-1, now)
        elif action in ("right", "next"):
            self.prayers.move(1, now)
        elif action == "next_city":
            self.prayers.cycle_city(1)
        elif action == "prev_city":
            self.prayers.cycle_city(-1)
        elif action == "reset":
            self.prayers.clear_selection()
        elif action.startswith("city:"):
            self.prayers.set_city(action.split(":", 1)[1])
        return self.prayers.schedule_snapshot(clock_12h=self.clock_12h)

    def media_action(self, action: str, now: float | None = None) -> dict[str, object]:
        """Send a transport / volume command and update the HUD.

        ``handled`` is False when no MPRIS player / mixer could be reached
        (the daemon then falls back to emitting a media key)."""
        now = time.monotonic() if now is None else now
        norm = action.replace("-", "_")
        handled = True
        if norm in MEDIA_HINTS:
            for i, (act, _lbl) in enumerate(MEDIA_DOCK):
                if act == norm or (act == "toggle" and norm in ("play_pause", "play", "pause")):
                    self.media_hud.selected_idx = i
            self.media_hud.set_hint(MEDIA_HINTS[norm], now, duration=1.1)
            handled = media_control(norm, bus_name=self.media.bus_name if self.media else "")
            if self.media and norm in ("toggle", "play_pause"):
                # optimistic: flip status and freeze/resume the interpolated position
                self.media.position_s = self.media.current_position(now)
                self.media.sampled_at = now
                self.media.status = "Paused" if self.media.status == "Playing" else "Playing"
        m = self.media
        return {
            "playing": bool(m and m.status == "Playing"),
            "status": m.status if m else "Stopped",
            "player": m.player if m else "",
            "title": m.title if m else "",
            "artist": m.artist if m else "",
            "album": m.album if m else "",
            "position_s": round(m.current_position(now), 1) if m else 0.0,
            "length_s": round(m.length_s, 1) if m else 0.0,
            "selected_idx": self.media_hud.selected_idx,
            "executed": norm,
            "handled": handled,
        }

    # -- control ------------------------------------------------------------
    def set_screen(self, name: str) -> None:
        """Switch screen. ``next`` / ``prev`` walk the rotation; ``dismiss`` only
        dismisses the top overlay (it never changes the screen)."""
        if name in ("next", "prev"):
            rot = [s for s in self.rotation if s in SCREENS] or list(SCREENS)
            if self.screen in rot:
                i = rot.index(self.screen) + (1 if name == "next" else -1)
                self.screen = rot[i % len(rot)]
            else:
                # current screen isn't in the rotation (e.g. picked via an L-key)
                self.screen = rot[0] if name == "next" else rot[-1]
            self.profile_sel = None
        elif name == "dismiss":
            self.dismiss()
        elif name in SCREENS:
            self.screen = name
            self.profile_sel = None
            self.dismiss_toast()

    def push_notification(self, n: Notification) -> None:
        # In-place update if replaces_id matches or identical app+summary is already at front
        for idx, existing in enumerate(self.notifications):
            if (n.replaces_id > 0 and existing.replaces_id == n.replaces_id) or (
                idx == 0 and existing.app == n.app and existing.summary == n.summary
            ):
                self.notifications[idx] = n
                if idx == 0:
                    self._notif_shown_at = time.monotonic()
                return
        self.notifications.append(n)

    def show_toast(self, title: str, line: str = "", seconds: float = 1.5) -> None:
        self.toast = Toast(title, line, time.monotonic() + seconds)

    def dismiss_toast(self) -> None:
        self.toast = None

    def clear_notifications(self) -> None:
        self.notifications.clear()
        self._notif_shown_at = None

    def dismiss(self) -> None:
        """Dismiss the topmost overlay (toast first, then the current notification)."""
        if self.toast:
            self.toast = None
        elif self.notifications:
            self.notifications.popleft()
            self._notif_shown_at = None

    def _current_notification(self, now: float) -> Notification | None:
        while self.notifications:
            n = self.notifications[0]
            if self._notif_shown_at is None:
                self._notif_shown_at = now
            if n.critical or now - self._notif_shown_at < self.notif_timeout:
                return n
            self.notifications.popleft()
            self._notif_shown_at = None
        return None

    # -- rendering ----------------------------------------------------------
    def render(self, now: float | None = None, wall: time.struct_time | None = None) -> Canvas:
        now = time.monotonic() if now is None else now
        wall = time.localtime() if wall is None else wall
        c = Canvas()
        if self.recording:
            self._draw_box(c, *self.recording)
            return c
        if self.toast and now < self.toast.until:
            self._draw_box(c, self.toast.title, self.toast.line)
            return c
        self.toast = None
        n = self._current_notification(now)
        if n:
            self._draw_notification(c, n, now, wall)
            return c
        getattr(self, f"_draw_{self.screen}")(c, now, wall)
        return c

    def _header(self, c: Canvas, title: str, wall: time.struct_time) -> None:
        """Shared header: inverted title badge on the left, clock on the right."""
        bw = font("5x8").text_width(title) + 6
        c.rect(0, 0, bw, 9, fill=True)
        c.text(3, 0, title, v=0)
        clk = fmt_clock(wall, self.clock_12h, seconds=False)
        c.text(WIDTH - 1 - font("5x8").text_width(clk), 0, clk)
        c.hline(0, 9, WIDTH, 1)

    def _draw_stats(self, c: Canvas, now: float, wall) -> None:
        s = self.stats or Snapshot()
        self._header(c, "SYSTEM", wall)
        bx, bw, tx = 18, 72, 94

        def row(y: int, label: str, frac: float | None, text: str) -> None:
            c.text(1, y, label)
            if frac is None:
                c.rect(bx, y + 1, bw, 7)
                c.text_center(y, "---", x0=bx, x1=bx + bw)
            else:
                c.bar(bx, y + 1, bw, 7, frac)
            c.text(tx, y, text)

        def temp(t: float | None) -> str:
            return f"{t:2.0f}C" if t is not None else ""

        row(11, "CPU", s.cpu, f"{s.cpu * 100:3.0f}% {temp(s.cpu_temp)}")
        row(19, "GPU", s.gpu, (f"{s.gpu * 100:3.0f}% " if s.gpu is not None else "") + temp(s.gpu_temp))
        row(27, "RAM", s.ram, f"{s.ram * 100:3.0f}% {s.ram_used_gb:4.1f}G")
        y = 35
        c.text(1, y, "NET")
        icon(c, bx, y + 3, ARROW_DOWN)
        c.text(bx + 7, y, human_rate(s.net_rx))
        icon(c, bx + 40, y + 3, ARROW_UP)
        c.text(bx + 47, y, human_rate(s.net_tx))
        c.sparkline(tx + 30, y + 1, WIDTH - tx - 30, 7, s.cpu_hist)

    def _draw_clock(self, c: Canvas, now: float, wall) -> None:
        c.text_center(1, fmt_clock(wall, self.clock_12h, seconds=True), "12x24")
        c.text_center(27, time.strftime("%a %d %b %Y", wall), "6x12")

    def _draw_media(self, c: Canvas, now: float, wall) -> None:
        clk = fmt_clock(wall, self.clock_12h, seconds=False)
        render_media(c, self.media, self.media_hud, now, clk, marquee, fit)

    def _draw_profile(self, c: Canvas, now: float, wall) -> None:
        p = self.profile
        self._header(c, "PROFILE" + (" (AUTO)" if p.auto else ""), wall)
        c.text(2, 12, fit(p.name, 104, "8x16"), "8x16")
        mode = STICK_MODE_SHORT.get(p.stick_mode, p.stick_mode.upper())
        c.text_right(WIDTH - 1, 12, "STICK")
        c.text_right(WIDTH - 1, 20, mode)
        sel = self.profile_sel
        for i in range(3):
            name = p.slots[i] if i < len(p.slots) else None
            x, w = i * 54, 52
            active = name is not None and p.slot == i
            focused = sel == i and not active
            fg = 0 if active else 1
            if active:
                c.rect(x, 31, w, 12, fill=True)
            else:
                c.rect(x, 31, w, 12)
                if focused:
                    c.rect(x + 1, 32, w - 2, 10)
            # slot digit | name: a divider instead of "M1 " leaves room for the name
            c.text(x + 2, 33, str(i + 1), v=fg)
            c.vline(x + 9, 33, 8, fg)
            c.text(x + 12, 33, fit(name, w - 14) if name else "-", v=fg)

    def _draw_screensaver(self, c: Canvas, now: float, _wall) -> None:
        render_screensaver(c, now, self.screensaver_effect)

    def _draw_pomodoro(self, c: Canvas, now: float, wall) -> None:
        clk = fmt_clock(wall, self.clock_12h, seconds=False)
        render_pomodoro(c, self.pomodoro, now, clk, on_complete=self._on_pomodoro_done)

    def tick(self, now: float | None = None) -> None:
        """Advance timers that must run even when their screen isn't shown."""
        self.pomodoro.tick(now=now, on_complete=self._on_pomodoro_done)

    def _on_pomodoro_done(self, title: str, body: str) -> None:
        self.push_notification(Notification(app="Pomodoro", summary=title, body=body))

    def _draw_prayers(self, c: Canvas, now: float, wall) -> None:
        clk = fmt_clock(wall, self.clock_12h, seconds=False)
        render_prayers(c, self.prayers, now, clk, clock_12h=self.clock_12h)

    def _draw_box(self, c: Canvas, title: str, line: str) -> None:
        c.rect(0, 0, WIDTH, HEIGHT)
        c.rect(2, 2, WIDTH - 4, HEIGHT - 4)
        if needs_complex_shaping(title, "6x12") or needs_complex_shaping(line, "5x8"):
            combined = f"{title}\n{line}" if line else title
            c.pango_text(5, 6, combined, width=WIDTH - 10, center=True, spacing_px=-5)
            return
        c.text_center(8, fit(title, WIDTH - 10, "6x12"), "6x12")
        if line:
            for i, ln in enumerate(wrap(line, WIDTH - 12)[:2]):
                c.text_center(22 + i * 9, ln)

    def _draw_notification(
        self,
        c: Canvas,
        n: Notification,
        now: float,
        wall: time.struct_time | None = None,
    ) -> None:
        wall = time.localtime() if wall is None else wall
        shown_at = self._notif_shown_at if self._notif_shown_at is not None else now
        elapsed = max(0.0, now - shown_at)

        # Render into a frame buffer (supports smooth slide-in over first 0.14s)
        card = Canvas(WIDTH, HEIGHT)

        # Outer border + 10px filled top header bar
        card.rect(0, 0, WIDTH, HEIGHT)
        hdr_invert = n.critical and (int(now * 3.5) % 2 == 1)
        if not hdr_invert:
            card.rect(0, 0, WIDTH, 10, fill=True)
        else:
            card.hline(0, 9, WIDTH, 1)

        fg_hdr = 1 if hdr_invert else 0

        # Left of header: 7x6 category pixel-art icon + app name
        icon(card, 3, 2, _notif_icon(n), v=fg_hdr)

        # Right of header: queue counter (e.g. +2) & compact clock
        clk_str = fmt_clock(wall, self.clock_12h, seconds=False)
        q_str = f"+{len(self.notifications) - 1} " if len(self.notifications) > 1 else ""
        crit_str = "! " if n.critical else ""
        right_str = f"{crit_str}{q_str}{clk_str}".strip()
        rw = font("5x8").text_width(right_str)
        card.text(WIDTH - 3 - rw, 1, right_str, "5x8", v=fg_hdr)

        app_max_w = max(24, WIDTH - 18 - rw)
        if needs_complex_shaping(n.app, "5x8"):
            card.pango_text(
                12,
                0,
                n.app,
                width=app_max_w,
                font_desc="Noto Sans Arabic UI Bold 7",
                v=fg_hdr,
                align="left",
            )
        else:
            card.text(12, 1, fit(n.app, app_max_w, "5x8"), "5x8", v=fg_hdr)

        summary = n.summary or n.app

        # Case 1: OSD / Progress bar notification (e.g. Volume / Brightness / Download %)
        if n.progress is not None:
            pct = max(0, min(100, n.progress))
            if needs_complex_shaping(summary, "6x12"):
                card.pango_text(4, 10, summary, width=WIDTH - 8, font_desc="Noto Sans Arabic UI Bold 8")
            else:
                card.text(4, 11, fit(summary, WIDTH - 8, "6x12"), "6x12")
            card.bar(4, 26, WIDTH - 38, 10, pct / 100.0)
            card.text_right(WIDTH - 4, 25, f"{pct:3d}%", "6x12")
        # Case 2: Arabic / RTL / Unicode notification
        elif needs_complex_shaping(summary, "6x12") or needs_complex_shaping(n.body, "5x8"):
            sum_lines = pango_wrap(summary, WIDTH - 8, font_desc="Noto Sans Arabic UI Bold 8") or [summary]
            body_lines = pango_wrap(n.body, WIDTH - 8, font_desc="Noto Sans Arabic UI Bold 8") if n.body else []
            card.pango_text(4, 10, sum_lines[0], width=WIDTH - 8, font_desc="Noto Sans Arabic UI Bold 8")
            if body_lines:
                idx = int(elapsed / 2.2) % len(body_lines)
                ptag = f"{idx + 1}/{len(body_lines)}" if len(body_lines) > 1 else ""
                pw = (font("5x8").text_width(ptag) + 6) if ptag else 0
                card.pango_text(
                    4 + pw,
                    24,
                    body_lines[idx],
                    width=WIDTH - 8 - pw,
                    font_desc="Noto Sans Arabic UI Bold 8",
                )
                if ptag:
                    card.text(3, 29, ptag, "5x8")
            elif len(sum_lines) > 1:
                card.pango_text(4, 24, sum_lines[1], width=WIDTH - 8, font_desc="Noto Sans Arabic UI Bold 8")
        # Case 3: Standard English / ASCII notification (with smooth title marquee & paged body)
        else:
            if font("6x12").text_width(summary) > WIDTH - 6:
                m_txt, off = marquee(summary, WIDTH - 6, "6x12", elapsed, speed=28.0)
                sub = Canvas(WIDTH - 6, 12)
                sub.text(off, 0, m_txt, "6x12")
                card.blit(sub, 3, 11)
            else:
                card.text(3, 11, summary, "6x12")

            lines = wrap(n.body, WIDTH - 6, "5x8")
            if lines:
                per_page = 2
                pages = max(1, (len(lines) + per_page - 1) // per_page)
                page = int(elapsed / 2.4) % pages
                chunk = lines[page * per_page : (page + 1) * per_page]
                for i, ln in enumerate(chunk):
                    card.text(3, 23 + i * 8, ln, "5x8")
                if pages > 1:
                    ptag = f"{page + 1}/{pages}"
                    pw = font("5x8").text_width(ptag)
                    card.rect(WIDTH - pw - 5, 32, pw + 4, 8, fill=True, v=0)
                    card.text(WIDTH - pw - 3, 32, ptag, "5x8", v=1)

        # Bottom countdown progress bar (y = 41..42)
        if not n.critical and self.notif_timeout > 0:
            rem = max(0.0, min(1.0, 1.0 - (elapsed / self.notif_timeout)))
            bar_w = round((WIDTH - 2) * rem)
            card.hline(1, HEIGHT - 2, WIDTH - 2, 0)
            if bar_w > 0:
                card.hline(1, HEIGHT - 2, bar_w, 1)

        # Smooth slide-in during first 120ms
        if 0.0 < elapsed < 0.12:
            y_slide = round((1.0 - elapsed / 0.12) * -14)
            c.blit(card, 0, y_slide)
        else:
            c.px[:] = card.px
