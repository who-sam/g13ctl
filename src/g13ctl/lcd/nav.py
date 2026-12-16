"""Thumbstick -> LCD navigation events.

One grammar for every LCD screen (only used when the profile's stick mode is "lcd"):

    ▲ / ▼   previous / next screen          (one step per flick)
    ◄ / ►   move the selection on the screen (repeats while held)
    click   press the selected control       (STICK_PRESS)

Screens without controls simply ignore ◄ / ► and click. While a notification or
toast is on top, any stick action dismisses it first.
"""

from __future__ import annotations

NAV_EVENTS = ("up", "down", "left", "right", "click")

PRESS_AT = 0.60       # deflection that counts as a flick
RELEASE_AT = 0.35     # must come back below this before the next flick
REPEAT_DELAY = 0.40   # ◄ / ► start repeating after this long...
REPEAT_EVERY = 0.16   # ...then repeat this often


class StickNav:
    """Edge-detects stick deflection into discrete NAV_EVENTS.

    ``update`` is state based: call it on every stick event *and* periodically
    (for hold-to-repeat); it only returns an event on a new flick or a repeat tick.
    """

    def __init__(self) -> None:
        self.dir: str | None = None
        self._since = 0.0
        self._last = 0.0

    def reset(self) -> None:
        self.dir = None

    def update(self, x: float, y: float, now: float) -> str | None:
        ax, ay = abs(x), abs(y)
        mag = max(ax, ay)
        d = ("left" if x < 0 else "right") if ax >= ay else ("up" if y < 0 else "down")
        if self.dir is None:
            if mag < PRESS_AT:
                return None
            self.dir = d
            self._since = self._last = now
            return d
        # a direction is held: it must come back to centre before another flick counts
        if mag < RELEASE_AT:
            self.dir = None
            return None
        if (
            d == self.dir
            and d in ("left", "right")
            and mag >= PRESS_AT
            and now - self._since >= REPEAT_DELAY
            and now - self._last >= REPEAT_EVERY
        ):
            self._last = now
            return d
        return None
