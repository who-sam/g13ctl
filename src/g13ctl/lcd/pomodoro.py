"""Pomodoro timer engine and 160x43 interactive LCD HUD with joystick dock."""

from __future__ import annotations

import math
import subprocess
import time
from dataclasses import dataclass
from typing import Callable

from .canvas import HEIGHT, WIDTH, Canvas, font

PHASE_FOCUS = "focus"
PHASE_SHORT_BREAK = "short_break"
PHASE_LONG_BREAK = "long_break"

FOCUS_PRESETS = [15, 20, 25, 30, 45, 60]
BREAK_PRESETS = [5, 10, 15, 20, 30]
#: the big MM:SS readout has room for two minute digits only
MAX_MINUTES = 99

# Custom heavy bevelled 10x17 hardware chronometer digits
BIG_DIGITS: dict[str, list[str]] = {
    "0": [
        ".11111111.",
        "1111111111",
        "111....111",
        "111....111",
        "111....111",
        "111....111",
        "111....111",
        "111....111",
        "111....111",
        "111....111",
        "111....111",
        "111....111",
        "111....111",
        "111....111",
        "111....111",
        "1111111111",
        ".11111111.",
    ],
    "1": [
        "....111...",
        "..11111...",
        ".111111...",
        "....111...",
        "....111...",
        "....111...",
        "....111...",
        "....111...",
        "....111...",
        "....111...",
        "....111...",
        "....111...",
        "....111...",
        "....111...",
        "....111...",
        ".11111111.",
        ".11111111.",
    ],
    "2": [
        ".11111111.",
        "1111111111",
        "111....111",
        ".......111",
        ".......111",
        ".......111",
        "......111.",
        "....1111..",
        "..1111....",
        ".111......",
        "111.......",
        "111.......",
        "111.......",
        "111.......",
        "111....111",
        "1111111111",
        ".11111111.",
    ],
    "3": [
        ".11111111.",
        "1111111111",
        "111....111",
        ".......111",
        ".......111",
        ".......111",
        ".......111",
        "..1111111.",
        "..1111111.",
        ".......111",
        ".......111",
        ".......111",
        ".......111",
        ".......111",
        "111....111",
        "1111111111",
        ".11111111.",
    ],
    "4": [
        ".....1111.",
        "....11111.",
        "...111111.",
        "..111.111.",
        ".111..111.",
        "111...111.",
        "111...111.",
        "111...111.",
        "1111111111",
        "1111111111",
        "......111.",
        "......111.",
        "......111.",
        "......111.",
        "......111.",
        ".....11111",
        ".....11111",
    ],
    "5": [
        "1111111111",
        "1111111111",
        "111.......",
        "111.......",
        "111.......",
        "111.......",
        "111111111.",
        "1111111111",
        ".......111",
        ".......111",
        ".......111",
        ".......111",
        ".......111",
        ".......111",
        "111....111",
        "1111111111",
        ".11111111.",
    ],
    "6": [
        ".11111111.",
        "1111111111",
        "111....111",
        "111.......",
        "111.......",
        "111.......",
        "111.......",
        "111111111.",
        "1111111111",
        "111....111",
        "111....111",
        "111....111",
        "111....111",
        "111....111",
        "111....111",
        "1111111111",
        ".11111111.",
    ],
    "7": [
        "1111111111",
        "1111111111",
        "111....111",
        ".......111",
        "......111.",
        "......111.",
        ".....111..",
        ".....111..",
        "....111...",
        "....111...",
        "...111....",
        "...111....",
        "...111....",
        "...111....",
        "...111....",
        "...111....",
        "...111....",
    ],
    "8": [
        ".11111111.",
        "1111111111",
        "111....111",
        "111....111",
        "111....111",
        "111....111",
        "111....111",
        ".11111111.",
        ".11111111.",
        "111....111",
        "111....111",
        "111....111",
        "111....111",
        "111....111",
        "111....111",
        "1111111111",
        ".11111111.",
    ],
    "9": [
        ".11111111.",
        "1111111111",
        "111....111",
        "111....111",
        "111....111",
        "111....111",
        "111....111",
        "1111111111",
        ".111111111",
        ".......111",
        ".......111",
        ".......111",
        ".......111",
        ".......111",
        "111....111",
        "1111111111",
        ".11111111.",
    ],
}


@dataclass
class PomodoroState:
    focus_mins: int = 25
    short_break_mins: int = 5
    long_break_mins: int = 15
    sessions_per_set: int = 4

    phase: str = PHASE_FOCUS
    session_idx: int = 1          # 1..sessions_per_set
    total_completed: int = 0
    running: bool = False
    remaining_s: float = 25 * 60.0
    total_s: float = 25 * 60.0
    last_tick: float | None = None

    # Bottom dock selection (◄ / ► moves it, click presses it):
    #   0 = START / PAUSE
    #   1 = SKIP to the next phase
    #   2 = DURATION (click cycles presets, keeps the time already done)
    #   3 = RESET (asks for a second click first when there is progress to lose)
    selected_idx: int = 0

    last_action_hint: str = ""
    last_action_until: float = 0.0
    #: monotonic deadline of a pending "click RESET again to confirm"
    reset_armed_until: float = 0.0
    #: what just finished, shown until the next phase is started ("" = nothing)
    finished_note: str = ""

    def phase_label(self) -> str:
        if self.phase == PHASE_FOCUS:
            return f"FOCUS {self.session_idx}/{self.sessions_per_set}"
        if self.phase == PHASE_SHORT_BREAK:
            return f"BREAK {self.short_break_mins}M"
        return f"LONG {self.long_break_mins}M"

    def default_duration_for(self, phase: str) -> float:
        if phase == PHASE_FOCUS:
            return self.focus_mins * 60.0
        if phase == PHASE_SHORT_BREAK:
            return self.short_break_mins * 60.0
        return self.long_break_mins * 60.0

    @property
    def completed_focus(self) -> int:
        return self.total_completed

    def remaining(self, now: float | None = None) -> int:
        if now is not None and self.running:
            self.tick(now=now)
        return max(0, int(round(self.remaining_s)))

    def current_target_mins(self) -> int:
        return max(1, int(round(self.total_s / 60.0)))

    def _set_hint(self, text: str, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        self.last_action_hint = text
        self.last_action_until = now + 1.1

    def move(self, delta: int, now: float | None = None) -> None:
        """◄ / ►: move the dock selection (clamped, no wrap-around)."""
        self.selected_idx = max(0, min(3, self.selected_idx + delta))
        self.reset_armed_until = 0.0

    def has_progress(self) -> bool:
        return self.running or self.remaining_s < self.total_s - 0.5

    def reset_armed(self, now: float) -> bool:
        return now < self.reset_armed_until

    def activate(self, now: float | None = None) -> None:
        """Click: press the selected dock button."""
        now = time.monotonic() if now is None else now
        if self.selected_idx == 0:
            self.toggle(now)
        elif self.selected_idx == 1:
            self.skip(now)
        elif self.selected_idx == 2:
            self.cycle_preset(now)
        else:
            # Resetting throws away time already done, so with progress on the
            # clock the first click only asks; a second click within 3 s resets.
            if self.has_progress() and not self.reset_armed(now):
                self.reset_armed_until = now + 3.0
                self._set_hint("AGAIN=RESET", now)
                return
            self.reset(now)

    def skip(self, now: float | None = None) -> None:
        """Jump to the next phase, keeping running if the timer was running."""
        now = time.monotonic() if now is None else now
        self.next_phase(now, auto_start=self.running, completed=False)
        self._set_hint("SKIPPED", now)

    def cycle_preset(self, now: float | None = None, step: int = 1) -> None:
        now = time.monotonic() if now is None else now
        presets = FOCUS_PRESETS if self.phase == PHASE_FOCUS else BREAK_PRESETS
        cur = self.current_target_mins()
        if cur in presets:
            idx = (presets.index(cur) + step) % len(presets)
        else:
            idx = 0
        mins = presets[idx]
        self.set_duration_minutes(mins, now)

    def set_duration_minutes(self, mins: int, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        mins = max(1, min(MAX_MINUTES, mins))
        if self.phase == PHASE_FOCUS:
            self.focus_mins = mins
        elif self.phase == PHASE_SHORT_BREAK:
            self.short_break_mins = mins
        else:
            self.long_break_mins = mins
        # Keep the time already done: changing 25 -> 30 minutes ten minutes in
        # leaves 20 to go, not a fresh 30. Never drop below a few seconds, so a
        # shorter length than what's done finishes the phase right away.
        if self.running:
            self.tick(now)
        done = max(0.0, self.total_s - self.remaining_s)
        self.total_s = mins * 60.0
        self.remaining_s = max(3.0 if done else self.total_s, self.total_s - done)
        if self.running:
            self.last_tick = now
        self._set_hint(f"{mins} MIN", now)

    def toggle(self, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        if self.running:
            self.tick(now)
        self.running = not self.running
        self.last_tick = now if self.running else None
        self.finished_note = ""
        self.reset_armed_until = 0.0
        self._set_hint("RUNNING" if self.running else "PAUSED", now)
        return self.running

    def start(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        self.running = True
        self.last_tick = now
        self.finished_note = ""
        self._set_hint("RUNNING", now)

    def pause(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        if self.running:
            self.tick(now)
        self.running = False
        self.last_tick = None
        self._set_hint("PAUSED", now)

    def reset(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        self.running = False
        self.last_tick = None
        self.reset_armed_until = 0.0
        self.finished_note = ""
        self.total_s = self.default_duration_for(self.phase)
        self.remaining_s = self.total_s
        self._set_hint("RESET", now)

    def adjust_minutes(self, delta_mins: int, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        delta_s = delta_mins * 60.0
        at_full = abs(self.remaining_s - self.total_s) < 1.5
        new_rem = min(MAX_MINUTES * 60.0, self.remaining_s + delta_s)
        # never below one minute -- but "-1" must not *add* time when less than a minute is left
        floor = min(60.0, self.remaining_s) if delta_s < 0 else 60.0
        self.remaining_s = max(floor, new_rem)
        if at_full or self.remaining_s > self.total_s:
            self.total_s = self.remaining_s
            new_m = max(1, int(round(self.total_s / 60.0)))
            if self.phase == PHASE_FOCUS:
                self.focus_mins = new_m
            elif self.phase == PHASE_SHORT_BREAK:
                self.short_break_mins = new_m
            else:
                self.long_break_mins = new_m
        sign = "+" if delta_mins > 0 else ""
        self._set_hint(f"{sign}{delta_mins} MIN", now)

    def prev_phase(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        order = [PHASE_FOCUS, PHASE_SHORT_BREAK, PHASE_LONG_BREAK]
        idx = (order.index(self.phase) - 1) % len(order)
        self.phase = order[idx]
        self.total_s = self.default_duration_for(self.phase)
        self.remaining_s = self.total_s
        self.running = False
        self.last_tick = None
        self._set_hint(self.phase_label().split()[0], now)

    def next_phase(self, now: float | None = None, auto_start: bool = False, completed: bool = True) -> tuple[str, str]:
        """Advance to the next Pomodoro phase and return (title, body) summary."""
        now = time.monotonic() if now is None else now
        if self.phase == PHASE_FOCUS:
            if completed:
                self.total_completed += 1
            if self.session_idx >= self.sessions_per_set:
                self.phase = PHASE_LONG_BREAK
                msg = ("Pomodoro Set Done!", f"Take a {self.long_break_mins}m Long Break")
            else:
                self.phase = PHASE_SHORT_BREAK
                msg = (f"Focus #{self.session_idx} Complete!", f"Take a {self.short_break_mins}m Short Break")
        else:
            if self.phase == PHASE_LONG_BREAK:
                self.session_idx = 1
            else:
                self.session_idx = min(self.sessions_per_set, self.session_idx + 1)
            self.phase = PHASE_FOCUS
            msg = ("Break Over!", f"Ready for Focus #{self.session_idx} ({self.focus_mins}m)")

        self.total_s = self.default_duration_for(self.phase)
        self.remaining_s = self.total_s
        self.running = auto_start
        self.last_tick = now if auto_start else None
        self.reset_armed_until = 0.0
        self.finished_note = ""
        self._set_hint(self.phase_label().split()[0], now)
        return msg

    def tick(self, now: float | None = None, on_complete: Callable[[str, str], None] | None = None) -> bool:
        """Advance countdown to ``now``. Returns True if a phase completed."""
        now = time.monotonic() if now is None else now
        if not self.running:
            self.last_tick = None
            return False
        if self.last_tick is None:
            self.last_tick = now
            return False
        dt = max(0.0, now - self.last_tick)
        self.last_tick = now
        self.remaining_s -= dt
        if self.remaining_s <= 0.0:
            finished = "FOCUS DONE" if self.phase == PHASE_FOCUS else "BREAK OVER"
            title, body = self.next_phase(now=now, auto_start=False, completed=True)
            self.finished_note = finished
            self._set_hint("DONE!", now)
            if on_complete:
                on_complete(title, body)
            try:
                subprocess.Popen(
                    ["notify-send", "-a", "g13ctl Pomodoro", title, body],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError:
                pass
            return True
        return False


_SAVED_FIELDS = (
    "focus_mins", "short_break_mins", "long_break_mins", "sessions_per_set",
    "phase", "session_idx", "total_completed", "total_s", "selected_idx", "finished_note",
)


def pomodoro_to_dict(st: PomodoroState, now: float, wall: float) -> dict:
    """The timer as plain data, so it survives a daemon restart.

    A running timer is stored as the wall-clock time it ends at: the daemon may
    be down for a while, and the countdown should have carried on meanwhile."""
    st.tick(now)
    d = {k: getattr(st, k) for k in _SAVED_FIELDS}
    d["running"] = st.running
    d["remaining_s"] = round(st.remaining_s, 1)
    if st.running:
        d["ends_at"] = round(wall + st.remaining_s, 1)
    return d


def pomodoro_from_dict(d: dict, now: float, wall: float) -> PomodoroState:
    st = PomodoroState()
    for k in _SAVED_FIELDS:
        want = (int, float) if k == "total_s" else type(getattr(st, k))
        if k in d and isinstance(d[k], want) and not isinstance(d[k], bool):
            setattr(st, k, d[k])
    st.total_s = max(60.0, float(st.total_s))
    if st.phase not in (PHASE_FOCUS, PHASE_SHORT_BREAK, PHASE_LONG_BREAK):
        st.phase = PHASE_FOCUS
    st.selected_idx = max(0, min(3, int(st.selected_idx)))
    st.sessions_per_set = max(1, int(st.sessions_per_set))
    st.session_idx = max(1, min(st.sessions_per_set, int(st.session_idx)))
    rem = d.get("remaining_s", st.total_s)
    st.remaining_s = float(rem) if isinstance(rem, (int, float)) else st.total_s
    if d.get("running") and isinstance(d.get("ends_at"), (int, float)):
        left = float(d["ends_at"]) - wall
        if left > 0:
            st.remaining_s = left
            st.running = True
            st.last_tick = now
        else:
            # It ran out while the daemon was down: land on the next phase, paused.
            finished = "FOCUS DONE" if st.phase == PHASE_FOCUS else "BREAK OVER"
            st.next_phase(now, auto_start=False, completed=True)
            st.finished_note = finished
    st.remaining_s = max(0.0, min(st.remaining_s, st.total_s))
    st.last_action_hint, st.last_action_until = "", 0.0
    return st


def _draw_big_time(c: Canvas, x: int, y: int, mm: int, ss: int, show_colon: bool = True) -> int:
    s = f"{mm:02d}:{ss:02d}"
    cx = x
    for ch in s:
        if ch == ":":
            if show_colon:
                c.rect(cx + 1, y + 4, 3, 3, fill=True)
                c.rect(cx + 1, y + 10, 3, 3, fill=True)
            cx += 6
        else:
            rows = BIG_DIGITS.get(ch, BIG_DIGITS["0"])
            for ry, row in enumerate(rows):
                for rx, bit in enumerate(row):
                    if bit == "1":
                        c.set(cx + rx, y + ry, 1)
            cx += 12
    return cx - x


def _draw_ring_gauge(c: Canvas, cx: int, cy: int, r: int, frac: float, running: bool, now: float) -> None:
    for deg in range(0, 360, 5):
        rad = math.radians(deg - 90)
        px = int(round(cx + r * math.cos(rad)))
        py = int(round(cy + r * math.sin(rad)))
        if (deg / 360.0) <= frac:
            c.set(px, py, 1)
            px2 = int(round(cx + (r - 1) * math.cos(rad)))
            py2 = int(round(cy + (r - 1) * math.sin(rad)))
            c.set(px2, py2, 1)
        elif deg % 30 == 0:
            c.set(px, py, 1)
    if running:
        spin_deg = (now * 120.0) % 360.0
        srad = math.radians(spin_deg - 90)
        c.set(int(round(cx + r * math.cos(srad))), int(round(cy + r * math.sin(srad))), 1)
        for dy in range(-3, 4):
            w = 4 - abs(dy)
            for dx in range(w):
                c.set(cx - 1 + dx, cy + dy, 1)
    else:
        c.rect(cx - 2, cy - 3, 2, 7, fill=True)
        c.rect(cx + 1, cy - 3, 2, 7, fill=True)


def _draw_pill(c: Canvas, x: int, y: int, w: int, h: int, label: str, selected: bool, icon_type: str = "") -> None:
    fg = 0 if selected else 1
    if selected:
        c.rect(x + 1, y, w - 2, h, fill=True, v=1)
        c.vline(x, y + 1, h - 2, 1)
        c.vline(x + w - 1, y + 1, h - 2, 1)
    else:
        c.hline(x + 1, y, w - 2, 1)
        c.hline(x + 1, y + h - 1, w - 2, 1)
        c.vline(x, y + 1, h - 2, 1)
        c.vline(x + w - 1, y + 1, h - 2, 1)

    tw = font("5x8").text_width(label)
    icon_w = {"skip": 9}.get(icon_type, 6 if icon_type else 0)
    total_w = tw + icon_w
    tx = x + (w - total_w) // 2
    ty = y  # 5x8 glyphs occupy rows 2..8, so y aligns 2px from top and 2px from bottom in h=11

    if icon_type == "play":
        for dy in range(5):
            row_w = 3 - abs(dy - 2)
            for dx in range(row_w):
                c.set(tx + dx, y + 3 + dy, fg)
        tx += 5
    elif icon_type == "skip":
        # label, then a >>| glyph after it
        c.text(tx, ty, label, "5x8", v=fg)
        gx = tx + tw + 2
        for k in (0, 3):
            for dy in range(5):
                for dx in range(3 - abs(dy - 2)):
                    c.set(gx + k + dx, y + 3 + dy, fg)
        c.vline(gx + 6, y + 3, 5, fg)
        return
    elif icon_type == "pause":
        c.rect(tx, y + 3, 1, 5, fill=True, v=fg)
        c.rect(tx + 2, y + 3, 1, 5, fill=True, v=fg)
        tx += 5

    c.text(tx, ty, label, "5x8", v=fg)


def render_pomodoro(
    c: Canvas,
    state: PomodoroState,
    now: float,
    clock_str: str,
    on_complete: Callable[[str, str], None] | None = None,
) -> None:
    """Render the 160x43 interactive Pomodoro HUD onto ``c``."""
    state.tick(now=now, on_complete=on_complete)

    # 1. Top Header Bar (y = 0..8) with inverted phase badge + session pips + clock
    badge_txt = state.phase_label()
    bw = font("5x8").text_width(badge_txt) + 6
    c.rect(0, 0, bw, 9, fill=True, v=1)
    c.text(3, 0, badge_txt, "5x8", v=0)

    for i in range(state.sessions_per_set):
        px = bw + 5 + i * 7
        done = (i + 1) < state.session_idx or (
            (i + 1) == state.session_idx and state.phase != PHASE_FOCUS
        )
        if done:
            c.rect(px, 2, 5, 5, fill=True)
        elif (i + 1) == state.session_idx and state.phase == PHASE_FOCUS:
            c.rect(px, 2, 5, 5, fill=False)
            c.set(px + 2, 4, 1)
        else:
            c.rect(px, 2, 5, 5, fill=False)

    cw = font("5x8").text_width(clock_str)
    c.text(WIDTH - 1 - cw, 0, clock_str, "5x8")
    c.hline(0, 9, WIDTH, 1)

    # 2. Center Hero Zone (y = 11..29): Radial Ring Gauge + Big Numerals + Status/Progress
    frac = 0.0
    if state.total_s > 0:
        frac = max(0.0, min(1.0, 1.0 - (state.remaining_s / state.total_s)))

    _draw_ring_gauge(c, 12, 20, 8, frac, state.running, now)

    rem = max(0, int(round(state.remaining_s)))
    mm, ss = rem // 60, rem % 60
    show_colon = (not state.running) or (int(now * 2) % 2 == 0)
    _draw_big_time(c, 26, 12, mm, ss, show_colon=show_colon)

    # Right column (x = 88..159): Status / Action Hint + Percentage + Progress Bar
    if now < state.last_action_until and state.last_action_hint:
        status_str = state.last_action_hint
    elif state.reset_armed(now):
        status_str = "AGAIN=RESET"
    elif state.finished_note and not state.running:
        status_str = state.finished_note
    elif state.running:
        status_str = "RUNNING"
    elif rem < int(round(state.total_s)):
        status_str = "PAUSED"
    else:
        status_str = "READY"

    c.text(88, 12, status_str, "5x8")
    pct_str = f"{int(round(frac * 100))}%"
    pw = font("5x8").text_width(pct_str)
    c.text(WIDTH - 1 - pw, 12, pct_str, "5x8")
    c.bar(88, 22, 71, 6, frac)

    # 3. Bottom Interactive Joystick Dock (y = 32..42, h = 11)
    pills = [
        ("PAUSE" if state.running else "START", "pause" if state.running else "play"),
        ("SKIP", "skip"),
        (f"{state.current_target_mins()}M", ""),
        ("SURE?" if state.reset_armed(now) else "RESET", ""),
    ]
    for i, (lbl, ico) in enumerate(pills):
        px = i * 40
        w = 40 if i == 3 else 39
        _draw_pill(c, px, 32, w, 11, lbl, selected=(i == state.selected_idx), icon_type=ico)
