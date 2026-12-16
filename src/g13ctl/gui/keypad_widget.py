"""Sculpted Logitech G13 hardware deck widget (LCD + 22 G-keys + Thumbstick pod)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gtk  # noqa: E402

from .. import actions, keys as K  # noqa: E402
from ..lcd.canvas import HEIGHT as LCD_H, WIDTH as LCD_W, Canvas  # noqa: E402


@dataclass
class KeyBox:
    name: str
    x: float
    y: float
    w: float
    h: float
    bindable: bool = True
    indented: bool = False  # tactile dish on G4, G10..G12, G17


# Virtual coordinate space of the hardware deck
BASE_W = 780.0
BASE_H = 440.0
LCD_RECT = (224.0, 18.0, 320.0, 86.0)  # 2x scale (320x86) embedded in top housing
STICK_CENTER = (656.0, 224.0)
STICK_RADIUS = 50.0


def _build_layout() -> list[KeyBox]:
    boxes: list[KeyBox] = []

    # Top-left M-bank buttons (M1..M3, MR)
    for i, name in enumerate(["M1", "M2", "M3", "MR"]):
        boxes.append(KeyBox(name, 26 + i * 46, 68, 40, 28, bindable=False))

    # Under-LCD buttons L1..L5 (bindable!)
    for i, name in enumerate(["L1", "L2", "L3", "L4", "L5"]):
        boxes.append(KeyBox(name, 228 + i * 64, 108, 56, 26, bindable=True))

    # Top-right backlight hardware button
    boxes.append(KeyBox("LIGHT", 574, 68, 62, 28, bindable=False))

    # Row 1: G1..G7 (slight ergonomic arc)
    arc1 = [4, 2, 0, -1, 0, 2, 4]
    for i in range(7):
        kname = f"G{i + 1}"
        boxes.append(
            KeyBox(
                kname,
                26 + i * 74,
                148 + arc1[i],
                68,
                58,
                indented=(kname == "G4"),
            )
        )

    # Row 2: G8..G14
    for i in range(7):
        kname = f"G{i + 8}"
        boxes.append(
            KeyBox(
                kname,
                26 + i * 74,
                214 + arc1[i],
                68,
                58,
                indented=(kname in ("G10", "G11", "G12")),
            )
        )

    # Row 3: G15..G19 (5 keys centered under G2..G6)
    arc3 = [2, 0, -1, 0, 2]
    for i in range(5):
        kname = f"G{i + 15}"
        boxes.append(
            KeyBox(
                kname,
                100 + i * 74,
                280 + arc3[i],
                68,
                58,
                indented=(kname == "G17"),
            )
        )

    # Row 4: G20..G22 (3 wide sculpted thumb/pinky keys)
    for i in range(3):
        boxes.append(KeyBox(f"G{i + 20}", 136 + i * 98, 348, 90, 56))

    # Right-hand Thumbstick cluster
    boxes.append(KeyBox("STICK_LEFT", 564, 294, 86, 44))
    boxes.append(KeyBox("STICK_PRESS", 658, 294, 92, 44))
    boxes.append(KeyBox("STICK_DOWN", 608, 348, 96, 44))
    return boxes


LAYOUT = _build_layout()

_TYPE_BADGE = {
    "key": "KEY",
    "cmd": "CMD",
    "text": "TXT",
    "macro": "MAC",
    "profile": "PRF",
    "lcd": "LCD",
}


def _round_rect(cr, x: float, y: float, w: float, h: float, r: float = 8.0) -> None:
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


class KeypadWidget(Gtk.DrawingArea):
    """Interactive sculpted G13 deck with embedded live LCD, RGB keycaps & thumbstick."""

    def __init__(
        self,
        on_key_selected: Callable[[str], None],
        on_key_cleared: Callable[[str], None] | None = None,
        on_lcd_clicked: Callable[[], None] | None = None,
        on_m_slot_clicked: Callable[[int], None] | None = None,
        on_stick_clicked: Callable[[], None] | None = None,
    ):
        super().__init__()
        self.on_key_selected = on_key_selected
        self.on_key_cleared = on_key_cleared
        self.on_lcd_clicked = on_lcd_clicked
        self.on_m_slot_clicked = on_m_slot_clicked
        self.on_stick_clicked = on_stick_clicked

        self.bindings: dict[str, dict] = {}
        self.rgb: tuple[int, int, int] = (90, 255, 110)
        self.brightness: int = 100
        self.selected: str | None = "G1"
        self.hovered: str | None = None
        self.pressed: set[str] = set()
        self.stick_xy: tuple[float, float] = (0.0, 0.0)
        self.deadzone: int = 20
        self.stick_mode: str = "lcd"
        self.active_m_slot: int | None = 0
        self.lcd_canvas: Canvas = Canvas()

        self.set_content_width(740)
        self.set_content_height(420)
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_draw_func(self._draw)

        # Left click: select key, click M-slot, or click embedded LCD
        click = Gtk.GestureClick.new()
        click.set_button(Gdk.BUTTON_PRIMARY)
        click.connect("pressed", self._on_left_click)
        self.add_controller(click)

        # Right click: quick-clear binding on a key
        rclick = Gtk.GestureClick.new()
        rclick.set_button(Gdk.BUTTON_SECONDARY)
        rclick.connect("pressed", self._on_right_click)
        self.add_controller(rclick)

        # Pointer motion for hover effects
        motion = Gtk.EventControllerMotion.new()
        motion.connect("motion", self._on_motion)
        motion.connect("leave", self._on_leave)
        self.add_controller(motion)

    def set_profile_data(
        self,
        bindings: dict[str, dict],
        rgb: tuple[int, int, int],
        deadzone: int,
        brightness: int = 100,
        active_m_slot: int | None = None,
        stick_mode: str = "lcd",
    ) -> None:
        self.bindings = dict(bindings)
        self.rgb = rgb
        self.deadzone = deadzone
        self.brightness = brightness
        self.active_m_slot = active_m_slot
        self.stick_mode = stick_mode
        self.queue_draw()

    def set_lcd_canvas(self, canvas: Canvas) -> None:
        self.lcd_canvas = canvas
        self.queue_draw()

    def set_key_pressed(self, key: str, is_down: bool) -> None:
        if is_down:
            self.pressed.add(key)
        else:
            self.pressed.discard(key)
        self.queue_draw()

    def set_stick(self, x: float, y: float) -> None:
        self.stick_xy = (x, y)
        self.queue_draw()

    def select_key(self, key: str) -> None:
        if key in K.BINDABLE:
            self.selected = key
            self.queue_draw()

    def _transform(self, width: float, height: float) -> tuple[float, float, float]:
        scale = min(width / BASE_W, height / BASE_H)
        scale = max(0.55, min(1.35, scale))
        ox = (width - BASE_W * scale) / 2.0
        oy = (height - BASE_H * scale) / 2.0
        return scale, ox, oy

    def _to_virtual(self, x: float, y: float) -> tuple[float, float]:
        w = float(self.get_width() or BASE_W)
        h = float(self.get_height() or BASE_H)
        scale, ox, oy = self._transform(w, h)
        return (x - ox) / scale, (y - oy) / scale

    def _on_left_click(self, _gesture, _n_press: int, x: float, y: float) -> None:
        vx, vy = self._to_virtual(x, y)
        lx, ly, lw, lh = LCD_RECT
        if lx <= vx <= lx + lw and ly <= vy <= ly + lh:
            if self.on_lcd_clicked:
                self.on_lcd_clicked()
            return

        cx, cy = STICK_CENTER
        if math.hypot(vx - cx, vy - cy) <= STICK_RADIUS + 8:
            if self.on_stick_clicked:
                self.on_stick_clicked()
            return

        for kb in LAYOUT:
            if kb.x <= vx <= kb.x + kb.w and kb.y <= vy <= kb.y + kb.h:
                if kb.bindable:
                    self.selected = kb.name
                    self.queue_draw()
                    self.on_key_selected(kb.name)
                elif kb.name in ("M1", "M2", "M3") and self.on_m_slot_clicked:
                    self.on_m_slot_clicked(int(kb.name[1]) - 1)
                return

    def _on_right_click(self, _gesture, _n_press: int, x: float, y: float) -> None:
        vx, vy = self._to_virtual(x, y)
        for kb in LAYOUT:
            if kb.x <= vx <= kb.x + kb.w and kb.y <= vy <= kb.y + kb.h and kb.bindable:
                self.selected = kb.name
                self.on_key_selected(kb.name)
                if self.on_key_cleared:
                    self.on_key_cleared(kb.name)
                self.queue_draw()
                return

    def _on_motion(self, _ctrl, x: float, y: float) -> None:
        vx, vy = self._to_virtual(x, y)
        hovered = None
        for kb in LAYOUT:
            if kb.x <= vx <= kb.x + kb.w and kb.y <= vy <= kb.y + kb.h:
                hovered = kb.name
                break
        if hovered != self.hovered:
            self.hovered = hovered
            self.queue_draw()

    def _on_leave(self, _ctrl) -> None:
        if self.hovered is not None:
            self.hovered = None
            self.queue_draw()

    def _draw_centered_text(self, cr, cx: float, cy: float, text: str) -> None:
        ext = cr.text_extents(text)
        cr.move_to(cx - (ext.width / 2.0 + ext.x_bearing), cy - (ext.height / 2.0 + ext.y_bearing))
        cr.show_text(text)

    def _draw(self, _area: Gtk.DrawingArea, cr, width: int, height: int) -> None:
        scale, ox, oy = self._transform(float(width), float(height))
        cr.save()
        cr.translate(ox, oy)
        cr.scale(scale, scale)

        br = max(0.22, self.brightness / 100.0)
        r, g, b = (c / 255.0 * br for c in self.rgb)
        raw_r, raw_g, raw_b = (c / 255.0 for c in self.rgb)

        cr.select_font_face("Sans", 0, 1)

        # 1. Outer sculpted G13 body chassis
        _round_rect(cr, 8, 6, BASE_W - 16, BASE_H - 14, 24.0)
        cr.set_source_rgba(0.08, 0.09, 0.11, 0.96)
        cr.fill_preserve()
        cr.set_source_rgba(raw_r, raw_g, raw_b, 0.22)
        cr.set_line_width(1.6)
        cr.stroke()

        # Inner recessed keywell plate
        _round_rect(cr, 16, 136, 532, 282, 16.0)
        cr.set_source_rgba(0.05, 0.06, 0.075, 0.95)
        cr.fill_preserve()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.05)
        cr.set_line_width(1.0)
        cr.stroke()

        # Right-hand Thumbstick Pod housing
        _round_rect(cr, 554, 136, 206, 282, 18.0)
        cr.set_source_rgba(0.055, 0.065, 0.08, 0.95)
        cr.fill_preserve()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.05)
        cr.set_line_width(1.0)
        cr.stroke()

        # 2. Top Embedded Live LCD Bezel (click to cycle screens)
        lx, ly, lw, lh = LCD_RECT
        _round_rect(cr, lx - 8, ly - 6, lw + 16, lh + 12, 8.0)
        cr.set_source_rgb(0.04, 0.05, 0.06)
        cr.fill_preserve()
        cr.set_source_rgba(raw_r, raw_g, raw_b, 0.35)
        cr.set_line_width(1.2)
        cr.stroke()

        # Backlit LCD surface inside the top bay
        cr.set_source_rgba(r * 0.14, g * 0.16, b * 0.14, 1.0)
        cr.rectangle(lx, ly, lw, lh)
        cr.fill()

        lit_r = min(1.0, max(0.38, r * 1.15))
        lit_g = min(1.0, max(0.38, g * 1.15))
        lit_b = min(1.0, max(0.38, b * 1.15))
        cr.set_source_rgb(lit_r, lit_g, lit_b)
        px = self.lcd_canvas.px
        for py_idx in range(LCD_H):
            row = py_idx * LCD_W
            yy = ly + py_idx * 2.0
            for px_idx in range(LCD_W):
                if px[row + px_idx]:
                    cr.rectangle(lx + px_idx * 2.0, yy, 1.75, 1.75)
        cr.fill()

        # Subtle chassis branding on left & right of LCD
        cr.set_font_size(10.0)
        cr.set_source_rgba(0.65, 0.70, 0.78, 0.55)
        cr.move_to(28, 38)
        cr.show_text("LOGITECH G13")
        cr.set_font_size(8.5)
        cr.set_source_rgba(0.55, 0.60, 0.68, 0.40)
        cr.move_to(28, 52)
        cr.show_text("ADVANCED GAMEBOARD")

        cr.move_to(576, 38)
        cr.show_text("CLICK LCD TO CYCLE")
        cr.move_to(576, 52)
        cr.show_text("R-CLICK KEY TO CLEAR")

        # 3. Draw all keys (M1..MR, L1..L5, G1..G22, STICK_*)
        for kb in LAYOUT:
            is_sel = kb.name == self.selected
            is_hov = kb.name == self.hovered
            is_down = kb.name in self.pressed
            spec = self.bindings.get(kb.name)
            btype = (spec or {}).get("type", "none")
            nav_reserved = kb.name == "STICK_PRESS" and self.stick_mode == "lcd"
            bound = nav_reserved or bool(spec and btype != "none")

            # M-slot active LED indicator above M1..M3
            if kb.name in ("M1", "M2", "M3"):
                slot_idx = int(kb.name[1]) - 1
                led_on = self.active_m_slot == slot_idx
                cr.arc(kb.x + kb.w / 2.0, kb.y - 6, 3.2, 0, 2 * math.pi)
                if led_on:
                    cr.set_source_rgba(1.0, 0.68, 0.18, 0.98)
                else:
                    cr.set_source_rgba(0.25, 0.27, 0.30, 0.6)
                cr.fill()

            # Outer keycap shadow / base
            rad = 9.0 if kb.h >= 50 else 6.0
            _round_rect(cr, kb.x, kb.y, kb.w, kb.h, rad)
            if is_down:
                cr.set_source_rgba(raw_r, raw_g, raw_b, 0.50)
            elif is_sel:
                cr.set_source_rgba(raw_r * 0.45, raw_g * 0.45, raw_b * 0.45, 0.88)
            elif is_hov and kb.bindable:
                cr.set_source_rgba(0.18, 0.21, 0.26, 0.96)
            elif not kb.bindable:
                cr.set_source_rgba(0.11, 0.12, 0.14, 0.90)
            elif bound:
                cr.set_source_rgba(0.13, 0.15, 0.19, 0.96)
            else:
                cr.set_source_rgba(0.09, 0.10, 0.125, 0.96)
            cr.fill_preserve()

            # Keycap border glow
            if is_sel or is_down:
                cr.set_source_rgba(max(0.45, raw_r), max(0.45, raw_g), max(0.45, raw_b), 0.98)
                cr.set_line_width(2.2)
            elif is_hov and kb.bindable:
                cr.set_source_rgba(max(0.4, raw_r), max(0.4, raw_g), max(0.4, raw_b), 0.75)
                cr.set_line_width(1.6)
            elif bound:
                cr.set_source_rgba(lit_r, lit_g, lit_b, 0.62)
                cr.set_line_width(1.4)
            else:
                cr.set_source_rgba(0.24, 0.27, 0.32, 0.65)
                cr.set_line_width(1.0)
            cr.stroke()

            # Inner keycap top surface bevel for main G-keys
            if kb.h >= 44:
                _round_rect(cr, kb.x + 3.5, kb.y + 3.0, kb.w - 7.0, kb.h - 7.5, rad - 2.5)
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.035 if not is_sel else 0.08)
                cr.set_line_width(0.8)
                cr.stroke()

            # Tactile homing bar on G4, G10..G12, G17
            if kb.indented:
                cr.set_source_rgba(lit_r, lit_g, lit_b, 0.65)
                cr.set_line_width(1.8)
                cr.move_to(kb.x + kb.w / 2.0 - 7.0, kb.y + kb.h - 6.0)
                cr.line_to(kb.x + kb.w / 2.0 + 7.0, kb.y + kb.h - 6.0)
                cr.stroke()

            # Key Name (top-left of keycap or centered on small buttons)
            disp_name = (
                kb.name.replace("STICK_LEFT", "STK L")
                .replace("STICK_PRESS", "STK CLICK")
                .replace("STICK_DOWN", "STK DOWN")
            )
            if kb.h < 32:
                cr.select_font_face("Sans", 0, 1)
                cr.set_font_size(8.5)
                if kb.bindable and bound:
                    short_lbl = (spec or {}).get("screen") or actions.describe(spec)
                    short_lbl = str(short_lbl).replace("screensaver", "anim").replace("pomodoro", "pomo")[:7]
                    cr.set_source_rgba(0.88, 0.92, 0.96, 0.90)
                    self._draw_centered_text(cr, kb.x + kb.w / 2.0, kb.y + 8.5, disp_name)
                    cr.select_font_face("Sans", 0, 0)
                    cr.set_font_size(8.0)
                    cr.set_source_rgba(lit_r, lit_g, lit_b, 0.95)
                    self._draw_centered_text(cr, kb.x + kb.w / 2.0, kb.y + kb.h - 7.0, short_lbl)
                else:
                    cr.set_source_rgba(0.82, 0.85, 0.90, 0.85 if kb.bindable else 0.55)
                    self._draw_centered_text(cr, kb.x + kb.w / 2.0, kb.y + kb.h / 2.0, disp_name)
                continue

            # Main keycap header: Key Name on left, Type Badge on right
            cr.select_font_face("Sans", 0, 1)
            cr.set_font_size(10.5)
            cr.set_source_rgba(0.94, 0.96, 0.99, 0.95)
            cr.move_to(kb.x + 7, kb.y + 16)
            cr.show_text(disp_name)

            badge = "NAV" if nav_reserved else (_TYPE_BADGE.get(btype) if bound else None)
            if badge:
                cr.set_font_size(7.5)
                cr.set_source_rgba(lit_r, lit_g, lit_b, 0.80)
                ext = cr.text_extents(badge)
                cr.move_to(kb.x + kb.w - ext.width - 7, kb.y + 14)
                cr.show_text(badge)

            # Binding description centered in lower half of keycap
            if kb.bindable:
                label = "LCD Select" if nav_reserved else actions.describe(spec)
                if label:
                    max_chars = 12 if kb.w >= 80 else 10
                    if len(label) > max_chars:
                        label = label[: max_chars - 1] + "…"
                    cr.select_font_face("Sans", 0, 0)
                    cr.set_font_size(9.5)
                    cr.set_source_rgba(lit_r, lit_g, lit_b, 0.98)
                    self._draw_centered_text(cr, kb.x + kb.w / 2.0, kb.y + kb.h - 15, label)
                else:
                    cr.select_font_face("Sans", 0, 0)
                    cr.set_font_size(8.5)
                    cr.set_source_rgba(0.45, 0.48, 0.54, 0.45)
                    self._draw_centered_text(cr, kb.x + kb.w / 2.0, kb.y + kb.h - 15, "—")

        # 4. Thumbstick Analog Radar Visualizer
        cx, cy = STICK_CENTER
        rad = STICK_RADIUS

        mode_tag = {
            "lcd": "STICK: LCD NAV",
            "mouse": "STICK: MOUSE",
            "wasd": "STICK: WASD",
            "arrows": "STICK: ARROWS",
            "none": "STICK: OFF",
        }.get(self.stick_mode, f"STICK: {self.stick_mode.upper()}")
        cr.select_font_face("Sans", 0, 1)
        cr.set_font_size(8.5)
        cr.set_source_rgba(lit_r, lit_g, lit_b, 0.78)
        self._draw_centered_text(cr, cx, cy - rad - 14, mode_tag)

        # Outer recessed well
        cr.arc(cx, cy, rad + 5, 0, 2 * math.pi)
        cr.set_source_rgba(0.03, 0.035, 0.045, 0.95)
        cr.fill()

        cr.arc(cx, cy, rad, 0, 2 * math.pi)
        cr.set_source_rgba(0.09, 0.10, 0.125, 0.98)
        cr.fill_preserve()
        cr.set_source_rgba(raw_r, raw_g, raw_b, 0.40)
        cr.set_line_width(1.5)
        cr.stroke()

        # Deadzone ring
        dz_r = rad * (self.deadzone / 100.0)
        if dz_r > 1:
            cr.arc(cx, cy, dz_r, 0, 2 * math.pi)
            cr.set_source_rgba(1.0, 0.55, 0.20, 0.10)
            cr.fill_preserve()
            cr.set_source_rgba(1.0, 0.60, 0.25, 0.45)
            cr.set_line_width(1.0)
            cr.stroke()

        # Crosshair ticks
        cr.set_source_rgba(0.40, 0.44, 0.50, 0.35)
        cr.set_line_width(1.0)
        cr.move_to(cx - rad + 5, cy)
        cr.line_to(cx + rad - 5, cy)
        cr.move_to(cx, cy - rad + 5)
        cr.line_to(cx, cy + rad - 5)
        cr.stroke()

        # Vector stem & analog stick hat
        sx, sy = self.stick_xy
        px = cx + sx * (rad - 8)
        py = cy + sy * (rad - 8)

        cr.set_source_rgba(lit_r, lit_g, lit_b, 0.55)
        cr.set_line_width(2.2)
        cr.move_to(cx, cy)
        cr.line_to(px, py)
        cr.stroke()

        cr.arc(px, py, 9.0, 0, 2 * math.pi)
        cr.set_source_rgba(0.15, 0.17, 0.20, 0.98)
        cr.fill_preserve()
        cr.set_source_rgba(lit_r, lit_g, lit_b, 0.95)
        cr.set_line_width(2.0)
        cr.stroke()

        cr.arc(px, py, 3.2, 0, 2 * math.pi)
        cr.set_source_rgba(lit_r, lit_g, lit_b, 0.98)
        cr.fill()

        cr.restore()
