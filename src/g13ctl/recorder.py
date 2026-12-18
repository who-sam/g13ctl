"""MR macro recording.

Flow: MR -> "press a G-key" -> G-key chosen -> recording -> MR -> saved.
Pressing MR while choosing the target cancels.

Sources:
  g13            records what the G13 itself emits (its bindings' output keys)
  all_keyboards  also reads every readable keyboard (needs an extra udev rule)
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable

from . import keys as K

log = logging.getLogger(__name__)

MIN_GAP_MS = 15        # shorter gaps are dropped
GAP_ROUND_MS = 10
MAX_GAP_MS = 5000


def events_to_steps(events: list[tuple[float, int, int]]) -> list[list]:
    """(t_seconds, code, value) -> macro steps, merging down+up pairs into taps."""
    evs = [(t, c, v) for t, c, v in events if v in (0, 1) and c in K.OUT_CODE_TO_NAME]
    # drop releases whose press happened before recording started
    pressed: set[int] = set()
    clean = []
    for t, c, v in evs:
        if v == 1:
            pressed.add(c)
            clean.append((t, c, v))
        elif c in pressed:
            pressed.discard(c)
            clean.append((t, c, v))
    # keys still down at the end get released
    if clean:
        t_end = clean[-1][0]
        clean.extend((t_end, c, 0) for c in sorted(pressed))

    steps: list[list] = []
    prev_t = None
    i = 0
    while i < len(clean):
        t, c, v = clean[i]
        if prev_t is not None:
            gap = (t - prev_t) * 1000
            if gap >= MIN_GAP_MS:
                steps.append(["sleep", int(min(MAX_GAP_MS, round(gap / GAP_ROUND_MS) * GAP_ROUND_MS))])
        name = K.OUT_CODE_TO_NAME[c]
        nxt = clean[i + 1] if i + 1 < len(clean) else None
        if v == 1 and nxt and nxt[1] == c and nxt[2] == 0 and (nxt[0] - t) * 1000 < 150:
            steps.append(["tap", name])
            prev_t = nxt[0]
            i += 2
            continue
        steps.append(["down" if v == 1 else "up", name])
        prev_t = t
        i += 1
    return steps


class Recorder:
    IDLE, TARGET, RECORDING = "idle", "target", "recording"

    def __init__(self, set_led: Callable[[bool], None], set_overlay: Callable[[tuple[str, str] | None], None],
                 save: Callable[[str, list], None], source: str = "g13"):
        self.set_led = set_led
        self.set_overlay = set_overlay
        self.save = save
        self.source = source
        self.state = self.IDLE
        self.target: str | None = None
        self.events: list[tuple[float, int, int]] = []
        self._tasks: list[asyncio.Task] = []
        self._devices: list = []

    # -- external hooks -----------------------------------------------------
    def on_output(self, code: int, value: int) -> None:
        """Listener for the virtual output device."""
        if self.state == self.RECORDING:
            self.events.append((time.monotonic(), code, value))

    def on_g13_key(self, name: str, value: int) -> bool:
        """Returns True if the key was consumed by the recorder."""
        if self.state == self.IDLE:
            if name == "MR" and value == 1:
                self.begin()
                return True
            return False
        if self.state == self.TARGET:
            if value != 1:
                # never swallow releases: a key held down before MR was pressed must
                # still release its output, or it stays stuck down
                return False
            if name == "MR":
                self.cancel()
            elif name in K.G_KEYS:
                self.start_recording(name)
            return True  # swallow every press while choosing
        # RECORDING
        if name == "MR":
            if value == 1:
                self.finish()
            return True
        if name in K.M_KEYS:
            return True  # no profile switching mid-recording
        return False

    # -- state machine ------------------------------------------------------
    def begin(self) -> None:
        if self.state != self.IDLE:
            return  # already choosing / recording (e.g. IPC "record start" twice)
        self.state = self.TARGET
        self.set_led(True)
        self.set_overlay(("Record macro", "press a G-key to record to (MR cancels)"))

    def cancel(self) -> None:
        self._stop_sources()
        self.state = self.IDLE
        self.target = None
        self.events = []
        self.set_led(False)
        self.set_overlay(None)

    def start_recording(self, target: str) -> None:
        self.target = target
        self.events = []
        self.state = self.RECORDING
        src = "your keyboards" if self.source == "all_keyboards" else "G13 output"
        self.set_overlay((f"REC -> {target}", f"recording {src}; MR to save"))
        self._start_blink()
        if self.source == "all_keyboards":
            self._start_keyboards()

    def finish(self) -> None:
        target = self.target
        steps = events_to_steps(self.events)
        self._stop_sources()
        self.state = self.IDLE
        self.target = None
        self.events = []
        self.set_led(False)
        self.set_overlay(None)
        if target and steps:
            self.save(target, steps)
        elif target:
            self.save(target, [])

    # -- helpers ------------------------------------------------------------
    def _start_blink(self) -> None:
        async def blink():
            on = True
            while True:
                self.set_led(on)
                on = not on
                await asyncio.sleep(0.5)
        try:
            self._tasks.append(asyncio.get_running_loop().create_task(blink()))
        except RuntimeError:
            pass

    def _start_keyboards(self) -> None:
        try:
            import evdev
        except ImportError:
            return
        own = ("g13ctl", "G13")
        for path in evdev.list_devices():
            try:
                d = evdev.InputDevice(path)
            except OSError:
                continue
            try:
                caps = d.capabilities().get(1, [])
                skip = any(o in d.name for o in own) or 30 not in caps  # 30 = KEY_A
            except OSError:
                skip = True
            if skip:
                d.close()
                continue
            self._devices.append(d)

            async def read(dev=d):
                try:
                    async for ev in dev.async_read_loop():
                        if ev.type == 1 and self.state == self.RECORDING:
                            # same clock as on_output(): evdev timestamps are
                            # CLOCK_REALTIME, mixing them produced bogus 5 s sleeps
                            self.events.append((time.monotonic(), ev.code, ev.value))
                except OSError:
                    pass
            self._tasks.append(asyncio.get_running_loop().create_task(read()))
        if not self._devices:
            log.warning("record_source=all_keyboards but no keyboard is readable; recording G13 output only")
            self.set_overlay((f"REC -> {self.target}", "no keyboard access: G13 output only"))

    def _stop_sources(self) -> None:
        for t in self._tasks:
            t.cancel()
        self._tasks = []
        for d in self._devices:
            try:
                d.close()
            except OSError:
                pass
        self._devices = []
