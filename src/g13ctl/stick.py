"""Thumbstick: normalisation, deadzone and mode mapping (mouse / wasd / arrows)."""

from __future__ import annotations

import asyncio
import math

from . import keys as K
from .config import StickConfig
from .output import Output

MOUSE_HZ = 125
MAX_SPEED = 18.0      # px per tick at full deflection, speed=1.0
PRESS_AT = 0.50       # key modes: deflection to press
RELEASE_AT = 0.35     # key modes: deflection to release (hysteresis)


def normalise(raw: int, lo: int, hi: int) -> float:
    """Map raw axis value to -1..1."""
    mid = (lo + hi) / 2.0
    half = max(1.0, (hi - lo) / 2.0)
    return max(-1.0, min(1.0, (raw - mid) / half))


def apply_deadzone(x: float, y: float, dz: float) -> tuple[float, float]:
    """Radial deadzone; rescales the remaining range back to 0..1."""
    mag = math.hypot(x, y)
    if mag <= dz or mag == 0:
        return 0.0, 0.0
    scaled = min(1.0, (mag - dz) / (1.0 - dz))
    return x / mag * scaled, y / mag * scaled


class Stick:
    def __init__(self, out: Output, cfg: StickConfig, ranges: tuple[int, int, int, int] = (0, 255, 0, 255)):
        self.out = out
        self.cfg = cfg
        self.xlo, self.xhi, self.ylo, self.yhi = ranges
        self.x = 0.0
        self.y = 0.0
        self.task: asyncio.Task | None = None
        self.dir_pressed = [False, False, False, False]   # up, left, down, right
        self._frac = [0.0, 0.0]
        self._codes = self._dir_codes()

    def _dir_codes(self) -> list[list[int]]:
        return [K.parse_combo(k) for k in self.cfg.direction_keys()]

    def reconfigure(self, cfg: StickConfig) -> None:
        self.release_dirs()
        self.cfg = cfg
        self._codes = self._dir_codes()
        self.update()

    # -- input --------------------------------------------------------------
    def on_abs(self, axis: int, raw: int) -> None:
        if axis == 0:
            self.x = normalise(raw, self.xlo, self.xhi)
        elif axis == 1:
            self.y = normalise(raw, self.ylo, self.yhi)
        self.update()

    def vector(self) -> tuple[float, float]:
        return apply_deadzone(self.x, self.y, self.cfg.deadzone / 100.0)

    def update(self) -> None:
        mode = self.cfg.mode
        if mode == "mouse":
            vx, vy = self.vector()
            if (vx or vy) and (self.task is None or self.task.done()):
                try:
                    self.task = asyncio.get_running_loop().create_task(self._mouse_loop())
                except RuntimeError:
                    pass  # no loop (unit tests call tick() directly)
        elif mode in ("wasd", "arrows"):
            self._update_dirs()

    # -- key modes ----------------------------------------------------------
    def _update_dirs(self) -> None:
        dz = self.cfg.deadzone / 100.0
        x, y = self.x, self.y
        if math.hypot(x, y) <= dz:
            x = y = 0.0
        # up, left, down, right: deflection along each direction
        amounts = [-y, -x, y, x]
        for i, a in enumerate(amounts):
            if not self.dir_pressed[i] and a >= PRESS_AT:
                self.dir_pressed[i] = True
                for c in self._codes[i]:
                    self.out.press(c)
            elif self.dir_pressed[i] and a < RELEASE_AT:
                self.dir_pressed[i] = False
                for c in reversed(self._codes[i]):
                    self.out.release(c)

    def release_dirs(self) -> None:
        for i, p in enumerate(self.dir_pressed):
            if p:
                self.dir_pressed[i] = False
                for c in reversed(self._codes[i]):
                    self.out.release(c)

    # -- mouse mode ---------------------------------------------------------
    def tick(self) -> bool:
        """Emit one mouse step. Returns False when centred (loop should stop)."""
        vx, vy = self.vector()
        if not vx and not vy:
            self._frac = [0.0, 0.0]
            return False
        mag = math.hypot(vx, vy)
        curve = mag ** self.cfg.accel
        sp = MAX_SPEED * self.cfg.speed * curve / mag
        fx = vx * sp + self._frac[0]
        fy = vy * sp + self._frac[1]
        dx, dy = int(fx), int(fy)
        self._frac = [fx - dx, fy - dy]
        self.out.move(dx, dy)
        return True

    async def _mouse_loop(self) -> None:
        period = 1.0 / MOUSE_HZ
        while self.cfg.mode == "mouse" and self.tick():
            await asyncio.sleep(period)

    def stop(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
        self.release_dirs()

    def set_ranges(self, xlo: int, xhi: int, ylo: int, yhi: int) -> None:
        """Use the device's real axis ranges (from EVIOCGABS) for normalisation."""
        if xhi > xlo and yhi > ylo:
            self.xlo, self.xhi, self.ylo, self.yhi = xlo, xhi, ylo, yhi

    def center(self) -> None:
        """Forget the last deflection (device gone): stop the mouse loop, release
        direction keys. Otherwise a stick held at unplug time keeps "deflected"
        and LCD navigation auto-repeats forever."""
        self.stop()
        self.x = self.y = 0.0
        self._frac = [0.0, 0.0]
