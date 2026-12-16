"""Virtual output devices (uinput) with press ref-counting.

Two separate uinput devices (keyboard, mouse) so libinput classifies each cleanly.
Ref-counting means two held G-keys that both send e.g. Ctrl don't release it early.
"""

from __future__ import annotations

import logging
from collections import Counter
from typing import Callable

from . import keys as K

log = logging.getLogger(__name__)

EV_SYN, EV_KEY, EV_REL = 0x00, 0x01, 0x02
REL_X, REL_Y, REL_HWHEEL, REL_WHEEL = 0x00, 0x01, 0x06, 0x08


class Output:
    """Base sink. Subclasses implement _emit_key/_emit_rel/_sync."""

    def __init__(self) -> None:
        self.held: Counter[int] = Counter()
        #: observers get (code, value) for every key transition actually emitted
        self.listeners: list[Callable[[int, int], None]] = []

    # -- public API ---------------------------------------------------------
    def press(self, code: int) -> None:
        self.held[code] += 1
        if self.held[code] == 1:
            self._emit_key(code, 1)
            self._sync(code)
            self._notify(code, 1)

    def release(self, code: int) -> None:
        if self.held[code] <= 0:
            return
        self.held[code] -= 1
        if self.held[code] == 0:
            del self.held[code]
            self._emit_key(code, 0)
            self._sync(code)
            self._notify(code, 0)

    def tap(self, code: int) -> None:
        """Instant press+release regardless of ref-count state."""
        self._emit_key(code, 1)
        self._sync(code)
        self._emit_key(code, 0)
        self._sync(code)
        self._notify(code, 1)
        self._notify(code, 0)

    def move(self, dx: int = 0, dy: int = 0, wheel: int = 0, hwheel: int = 0) -> None:
        if dx or dy or wheel or hwheel:
            self._emit_rel(dx, dy, wheel, hwheel)

    def release_all(self) -> None:
        for code in list(self.held):
            self.held[code] = 1
            self.release(code)

    def close(self) -> None:
        self.release_all()

    # -- internals ----------------------------------------------------------
    def _notify(self, code: int, value: int) -> None:
        for cb in self.listeners:
            try:
                cb(code, value)
            except Exception:  # pragma: no cover - observer bugs must not break output
                log.exception("output listener failed")

    def _emit_key(self, code: int, value: int) -> None:
        raise NotImplementedError

    def _emit_rel(self, dx: int, dy: int, wheel: int, hwheel: int) -> None:
        raise NotImplementedError

    def _sync(self, code: int) -> None:
        pass


class FakeOutput(Output):
    """In-memory sink for tests: records ('key', code, value) / ('rel', dx, dy, w, hw)."""

    def __init__(self) -> None:
        super().__init__()
        self.events: list[tuple] = []

    def _emit_key(self, code: int, value: int) -> None:
        self.events.append(("key", code, value))

    def _emit_rel(self, dx, dy, wheel, hwheel) -> None:
        self.events.append(("rel", dx, dy, wheel, hwheel))

    def keys(self) -> list[tuple[int, int]]:
        return [(e[1], e[2]) for e in self.events if e[0] == "key"]


class UInputOutput(Output):
    def __init__(self) -> None:
        super().__init__()
        from evdev import UInput  # imported lazily: tests don't need evdev

        self.kbd = UInput({EV_KEY: K.KEYBOARD_CODES}, name="g13ctl virtual keyboard")
        self.mouse = UInput(
            {EV_KEY: sorted(K.MOUSE_BUTTONS), EV_REL: [REL_X, REL_Y, REL_HWHEEL, REL_WHEEL]},
            name="g13ctl virtual mouse",
        )

    def _dev(self, code: int):
        return self.mouse if code in K.MOUSE_BUTTONS else self.kbd

    def _emit_key(self, code: int, value: int) -> None:
        self._dev(code).write(EV_KEY, code, value)

    def _sync(self, code: int) -> None:
        self._dev(code).syn()

    def _emit_rel(self, dx, dy, wheel, hwheel) -> None:
        m = self.mouse
        if dx:
            m.write(EV_REL, REL_X, dx)
        if dy:
            m.write(EV_REL, REL_Y, dy)
        if wheel:
            m.write(EV_REL, REL_WHEEL, wheel)
        if hwheel:
            m.write(EV_REL, REL_HWHEEL, hwheel)
        m.syn()

    def close(self) -> None:
        super().close()
        self.kbd.close()
        self.mouse.close()
