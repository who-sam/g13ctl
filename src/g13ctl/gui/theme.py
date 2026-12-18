"""Follow the Omarchy theme (colors.toml) and Hyprland's window rounding, live.

Without Omarchy the palette falls back to a neutral dark theme with a yellow
accent, so the app still looks deliberate on any desktop.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from PySide6.QtCore import Property, QFileSystemWatcher, QObject, QTimer, Signal, Slot
from PySide6.QtGui import QColor

THEME_DIR = Path(os.environ["G13CTL_THEME_DIR"]) if os.environ.get("G13CTL_THEME_DIR") else Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")) / "omarchy" / "current" / "theme"

FALLBACK = {
    "accent": "#FFD60A",
    "background": "#16161a",
    "foreground": "#d4d4d8",
    "selection": "#2a2a31",
    "muted": "#52525b",
    "red": "#f87171",
    "yellow": "#facc15",
    "green": "#4ade80",
    "blue": "#60a5fa",
    "cyan": "#22d3ee",
    "magenta": "#c084fc",
    "orange": "#fb923c",
}

_LINE = re.compile(r"""^\s*([A-Za-z0-9_]+)\s*=\s*["']?(#[0-9A-Fa-f]{3,8})["']?\s*(?:#.*)?$""")
_MODE = re.compile(r"""^\s*mode\s*=\s*["']?(light|dark)["']?""")


def read_theme_colors(path: Path) -> tuple[dict[str, str], str | None]:
    """Parse colors.toml leniently: quoted, bare or commented values all work."""
    colors: dict[str, str] = {}
    mode = None
    try:
        text = path.read_text()
    except OSError:
        return colors, mode
    for line in text.splitlines():
        m = _LINE.match(line)
        if m:
            colors[m.group(1)] = m.group(2)
            continue
        m = _MODE.match(line)
        if m:
            mode = m.group(1)
    return colors, mode


def _luma(hex_color: str) -> float:
    c = QColor(hex_color)
    return 0.2126 * c.redF() + 0.7152 * c.greenF() + 0.0722 * c.blueF()


class Theme(QObject):
    changed = Signal()

    def __init__(self, theme_dir: Path = THEME_DIR, parent: QObject | None = None):
        super().__init__(parent)
        self._dir = theme_dir
        self._colors: dict[str, str] = dict(FALLBACK)
        self._light = False
        self._radius = 6
        self._watcher = QFileSystemWatcher(self)
        self._watcher.fileChanged.connect(self._schedule)
        self._watcher.directoryChanged.connect(self._schedule)
        self._debounce = QTimer(self, singleShot=True, interval=150)
        self._debounce.timeout.connect(self.reload)
        self.reload()
        self._read_rounding()

    # -- loading -------------------------------------------------------------
    def _schedule(self, *_):
        self._debounce.start()

    def _arm(self) -> None:
        # A theme switch replaces files and symlinks, so re-arm on every change and
        # watch the nearest existing ancestor so a later Omarchy install is noticed.
        paths = self._watcher.files() + self._watcher.directories()
        if paths:
            self._watcher.removePaths(paths)
        target = self._dir / "colors.toml"
        if target.exists():
            self._watcher.addPath(str(target))
        p = self._dir
        while not p.exists() and p != p.parent:
            p = p.parent
        self._watcher.addPath(str(p))
        if self._dir.parent.exists():
            self._watcher.addPath(str(self._dir.parent))

    @Slot()
    def reload(self) -> None:
        colors, mode = read_theme_colors(self._dir / "colors.toml")
        merged = dict(FALLBACK)
        merged.update(colors)
        self._colors = merged
        self._light = (mode == "light") if mode else _luma(merged["background"]) > 0.5
        self._arm()
        self.changed.emit()

    def _read_rounding(self) -> None:
        if not shutil.which("hyprctl"):
            return
        try:
            out = subprocess.run(
                ["hyprctl", "getoption", "decoration:rounding", "-j"],
                capture_output=True, text=True, timeout=1.0,
            ).stdout
            self._radius = max(0, min(16, int(json.loads(out).get("int", 6))))
            self.changed.emit()
        except (OSError, ValueError, subprocess.SubprocessError):
            pass

    # -- helpers -------------------------------------------------------------
    def _c(self, name: str, fallback: str | None = None) -> QColor:
        return QColor(self._colors.get(name) or self._colors.get(fallback or "", FALLBACK.get(name, "#888888")))

    def _mix(self, a: QColor, b: QColor, t: float) -> QColor:
        return QColor.fromRgbF(
            a.redF() + (b.redF() - a.redF()) * t,
            a.greenF() + (b.greenF() - a.greenF()) * t,
            a.blueF() + (b.blueF() - a.blueF()) * t,
            1.0,
        )

    # -- properties ----------------------------------------------------------
    @Property(bool, notify=changed)
    def light(self) -> bool:
        return self._light

    @Property(int, notify=changed)
    def radius(self) -> int:
        return self._radius

    @Property(QColor, notify=changed)
    def accent(self) -> QColor:
        return self._c("accent")

    @Property(QColor, notify=changed)
    def accentForeground(self) -> QColor:
        return QColor("#111111") if _luma(self._colors["accent"]) > 0.55 else QColor("#ffffff")

    @Property(QColor, notify=changed)
    def background(self) -> QColor:
        return self._c("background")

    @Property(QColor, notify=changed)
    def foreground(self) -> QColor:
        return self._c("bright_foreground", "foreground") if not self._light else self._c("foreground")

    @Property(QColor, notify=changed)
    def text(self) -> QColor:
        return self._c("foreground")

    @Property(QColor, notify=changed)
    def dim(self) -> QColor:
        return self._mix(self._c("background"), self._c("foreground"), 0.55)

    @Property(QColor, notify=changed)
    def surface(self) -> QColor:
        """Cards and panels: one step away from the background."""
        if "lighter_background" in self._colors and not self._light:
            return self._c("lighter_background")
        return self._mix(self._c("background"), self._c("foreground"), 0.06)

    @Property(QColor, notify=changed)
    def surfaceAlt(self) -> QColor:
        """Sunken areas (sidebar, wells)."""
        if "dark_background" in self._colors and not self._light:
            return self._c("dark_background")
        return self._mix(self._c("background"), self._c("foreground"), 0.03)

    @Property(QColor, notify=changed)
    def border(self) -> QColor:
        return self._mix(self._c("background"), self._c("foreground"), 0.14)

    @Property(QColor, notify=changed)
    def selection(self) -> QColor:
        return self._c("selection")

    @Property(QColor, notify=changed)
    def red(self) -> QColor:
        return self._c("red")

    @Property(QColor, notify=changed)
    def green(self) -> QColor:
        return self._c("green")

    @Property(QColor, notify=changed)
    def yellow(self) -> QColor:
        return self._c("yellow")

    @Property(QColor, notify=changed)
    def blue(self) -> QColor:
        return self._c("blue")

    @Property(QColor, notify=changed)
    def cyan(self) -> QColor:
        return self._c("cyan")

    @Property(QColor, notify=changed)
    def magenta(self) -> QColor:
        return self._c("magenta")

    @Property(QColor, notify=changed)
    def orange(self) -> QColor:
        return self._c("orange", "yellow")
