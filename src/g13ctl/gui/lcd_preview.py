"""Live 160x43 LCD dot-matrix preview widget for GTK4."""

from __future__ import annotations

import math

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from ..lcd.canvas import HEIGHT, WIDTH, Canvas  # noqa: E402


def _round_rect(cr, x: float, y: float, w: float, h: float, r: float) -> None:
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


class LcdPreview(Gtk.DrawingArea):
    """Authentic dot-matrix 160x43 LCD preview with RGB backlight & bezel."""

    def __init__(self, scale: int = 3):
        super().__init__()
        self.scale = scale
        self.canvas = Canvas()
        self.rgb: tuple[int, int, int] = (90, 255, 110)
        self.brightness: int = 100
        self.set_content_width(WIDTH * scale + 24)
        self.set_content_height(HEIGHT * scale + 24)
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.CENTER)
        self.set_draw_func(self._draw)

    def set_canvas(self, canvas: Canvas) -> None:
        self.canvas = canvas
        self.queue_draw()

    def set_color(self, rgb: tuple[int, int, int], brightness: int | None = None) -> None:
        self.rgb = rgb
        if brightness is not None:
            self.brightness = brightness
        self.queue_draw()

    def _draw(self, _area: Gtk.DrawingArea, cr, width: int, height: int) -> None:
        s = self.scale
        scr_w = WIDTH * s
        scr_h = HEIGHT * s
        ox = max(8, (width - scr_w) // 2)
        oy = max(8, (height - scr_h) // 2)

        # Outer metallic / dark polymer bezel
        _round_rect(cr, ox - 8, oy - 8, scr_w + 16, scr_h + 16, 8.0)
        cr.set_source_rgb(0.06, 0.07, 0.09)
        cr.fill_preserve()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.10)
        cr.set_line_width(1.2)
        cr.stroke()

        # Inner recessed screen well
        _round_rect(cr, ox - 3, oy - 3, scr_w + 6, scr_h + 6, 4.0)
        cr.set_source_rgb(0.03, 0.04, 0.05)
        cr.fill()

        scale_br = max(0.20, self.brightness / 100.0)
        r, g, b = (c / 255.0 * scale_br for c in self.rgb)

        # Subtle LCD substrate glow
        cr.set_source_rgba(r * 0.14, g * 0.16, b * 0.14, 1.0)
        cr.rectangle(ox, oy, scr_w, scr_h)
        cr.fill()

        # Subtle unlit pixel matrix grid when scale >= 3
        if s >= 3:
            cr.set_source_rgba(r * 0.22, g * 0.24, b * 0.22, 0.35)
            for y in range(0, HEIGHT, 2):
                cr.rectangle(ox, oy + y * s, scr_w, 0.5)
            cr.fill()

        # Lit pixels with crisp dot-matrix gap
        lit_r = min(1.0, max(0.35, r * 1.15))
        lit_g = min(1.0, max(0.35, g * 1.15))
        lit_b = min(1.0, max(0.35, b * 1.15))
        cr.set_source_rgb(lit_r, lit_g, lit_b)

        px = self.canvas.px
        pad = 0.35 if s >= 3 else (0.15 if s == 2 else 0.0)
        dot_size = s - pad
        for y in range(HEIGHT):
            row = y * WIDTH
            py = oy + y * s
            for x in range(WIDTH):
                if px[row + x]:
                    cr.rectangle(ox + x * s, py, dot_size, dot_size)
        cr.fill()
