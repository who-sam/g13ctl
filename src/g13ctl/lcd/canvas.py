"""LCD rendering primitives: BDF pixel fonts and a 160x43 1-bit canvas.

Pure Python (no Pillow) so the daemon has no imaging dependency.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

WIDTH = 160
HEIGHT = 43
FONT_DIR = Path(__file__).parent / "font"


class Glyph:
    __slots__ = ("dwidth", "w", "h", "xoff", "yoff", "rows")

    def __init__(self, dwidth, w, h, xoff, yoff, rows):
        self.dwidth, self.w, self.h, self.xoff, self.yoff, self.rows = dwidth, w, h, xoff, yoff, rows


class BDFFont:
    """Minimal BDF reader (fixed-cell fonts like Spleen)."""

    def __init__(self, path: Path):
        self.glyphs: dict[int, Glyph] = {}
        self.ascent = 0
        self.descent = 0
        self._parse(path.read_text(errors="replace").splitlines())
        self.height = self.ascent + self.descent
        self.default = self.glyphs.get(ord("?"))

    def _parse(self, lines: list[str]) -> None:
        i = 0
        n = len(lines)
        while i < n:
            ln = lines[i]
            if ln.startswith("FONT_ASCENT"):
                self.ascent = int(ln.split()[1])
            elif ln.startswith("FONT_DESCENT"):
                self.descent = int(ln.split()[1])
            elif ln.startswith("STARTCHAR"):
                enc = dw = None
                w = h = xo = yo = 0
                i += 1
                while not lines[i].startswith("BITMAP"):
                    p = lines[i].split()
                    if p[0] == "ENCODING":
                        enc = int(p[1])
                    elif p[0] == "DWIDTH":
                        dw = int(p[1])
                    elif p[0] == "BBX":
                        w, h, xo, yo = map(int, p[1:5])
                    i += 1
                i += 1
                rows = []
                nbits = ((w + 7) // 8) * 8
                while not lines[i].startswith("ENDCHAR"):
                    v = int(lines[i].strip() or "0", 16)
                    rows.append([(v >> (nbits - 1 - c)) & 1 for c in range(w)])
                    i += 1
                if enc is not None and enc >= 0:
                    self.glyphs[enc] = Glyph(dw if dw is not None else w, w, h, xo, yo, rows)
            i += 1

    def glyph(self, ch: str) -> Glyph | None:
        return self.glyphs.get(ord(ch), self.default)

    def text_width(self, s: str) -> int:
        return sum(g.dwidth for g in (self.glyph(c) for c in s) if g)


@lru_cache(maxsize=None)
def font(name: str) -> BDFFont:
    """Fonts: '5x8', '6x12', '8x16', '12x24' (Spleen, BSD-2-Clause)."""
    return BDFFont(FONT_DIR / f"spleen-{name}.bdf")


class Canvas:
    """160x43 monochrome image; one byte per pixel (0/1) for simplicity."""

    def __init__(self, width: int = WIDTH, height: int = HEIGHT):
        self.w = width
        self.h = height
        self.px = bytearray(width * height)

    # -- pixels -------------------------------------------------------------
    def clear(self, v: int = 0) -> None:
        self.px[:] = bytes([v]) * len(self.px)

    def set(self, x: int, y: int, v: int = 1) -> None:
        if 0 <= x < self.w and 0 <= y < self.h:
            self.px[y * self.w + x] = v

    def get(self, x: int, y: int) -> int:
        return self.px[y * self.w + x]

    # -- shapes -------------------------------------------------------------
    def hline(self, x: int, y: int, length: int, v: int = 1) -> None:
        for i in range(length):
            self.set(x + i, y, v)

    def vline(self, x: int, y: int, length: int, v: int = 1) -> None:
        for i in range(length):
            self.set(x, y + i, v)

    def rect(self, x: int, y: int, w: int, h: int, fill: bool = False, v: int = 1) -> None:
        if fill:
            for yy in range(y, y + h):
                self.hline(x, yy, w, v)
        else:
            self.hline(x, y, w, v)
            self.hline(x, y + h - 1, w, v)
            self.vline(x, y, h, v)
            self.vline(x + w - 1, y, h, v)

    def invert(self, x: int, y: int, w: int, h: int) -> None:
        for yy in range(max(0, y), min(self.h, y + h)):
            for xx in range(max(0, x), min(self.w, x + w)):
                i = yy * self.w + xx
                self.px[i] ^= 1

    def bar(self, x: int, y: int, w: int, h: int, frac: float) -> None:
        """Outlined horizontal progress bar filled to ``frac`` (0..1)."""
        self.rect(x, y, w, h)
        inner = max(0, min(w - 4, round((w - 4) * max(0.0, min(1.0, frac)))))
        if inner:
            self.rect(x + 2, y + 2, inner, h - 4, fill=True)

    def sparkline(self, x: int, y: int, w: int, h: int, values: list[float]) -> None:
        """Plot values (0..1) right-aligned in a w*h box, one column each."""
        vals = values[-w:]
        off = w - len(vals)
        for i, v in enumerate(vals):
            hh = round(max(0.0, min(1.0, v)) * (h - 1)) + (1 if v > 0 else 0)
            self.vline(x + off + i, y + h - hh, hh)

    # -- text ---------------------------------------------------------------
    def text(self, x: int, y: int, s: str, fnt: str = "5x8", v: int = 1) -> int:
        """Draw ``s`` with its cell top at y. Returns advance width in px."""
        f = font(fnt)
        cx = x
        for ch in s:
            g = f.glyph(ch)
            if g is None:
                continue
            top = y + f.ascent - (g.yoff + g.h)
            for ry, row in enumerate(g.rows):
                for rx, bit in enumerate(row):
                    if bit:
                        self.set(cx + g.xoff + rx, top + ry, v)
            cx += g.dwidth
        return cx - x

    def text_center(self, y: int, s: str, fnt: str = "5x8", x0: int = 0, x1: int | None = None) -> None:
        x1 = self.w if x1 is None else x1
        tw = font(fnt).text_width(s)
        self.text(x0 + max(0, (x1 - x0 - tw) // 2), y, s, fnt)

    def text_right(self, x_right: int, y: int, s: str, fnt: str = "5x8") -> None:
        self.text(x_right - font(fnt).text_width(s), y, s, fnt)

    def blit(self, other: "Canvas", x: int = 0, y: int = 0) -> None:
        for yy in range(other.h):
            for xx in range(other.w):
                if other.px[yy * other.w + xx]:
                    self.set(x + xx, y + yy, 1)

    def pango_text(
        self,
        x: int,
        y: int,
        s: str,
        width: int | None = None,
        font_desc: str = "Noto Sans Arabic UI Bold 8",
        v: int = 1,
        center: bool = False,
        align: str = "auto",
        spacing_px: int = -4,
    ) -> int:
        """Render complex/RTL/Unicode text (e.g. Arabic) via PangoCairo onto the canvas.

        ``align`` can be ``'auto'`` (physical right if text has RTL, else physical left),
        ``'left'`` (always physical left), or ``'right'`` (always physical right).
        """
        box_w = (self.w - x) if width is None else width
        if not s or box_w <= 0:
            return 0
        ctx = _pango_context()
        if ctx is None:
            return self._fallback_text(x, y, s, box_w, v, center, align)
        Pango, PangoCairo, cairo, opts = ctx
        surf = cairo.ImageSurface(cairo.FORMAT_A8, max(1, box_w), self.h)
        cr = cairo.Context(surf)
        cr.set_font_options(opts)
        layout = PangoCairo.create_layout(cr)
        PangoCairo.context_set_font_options(layout.get_context(), opts)
        layout.set_width(box_w * Pango.SCALE)
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_auto_dir(True)
        layout.set_spacing(spacing_px * Pango.SCALE)
        if center:
            layout.set_alignment(Pango.Alignment.CENTER)
        else:
            want_right = has_rtl(s) if align == "auto" else (align == "right")
            para_rtl = _first_strong_is_rtl(s)
            # In Pango, Alignment.LEFT means paragraph-start (physical right for RTL paragraphs)
            if want_right:
                layout.set_alignment(Pango.Alignment.LEFT if para_rtl else Pango.Alignment.RIGHT)
            else:
                layout.set_alignment(Pango.Alignment.RIGHT if para_rtl else Pango.Alignment.LEFT)
        layout.set_font_description(Pango.FontDescription(font_desc))
        layout.set_text(s, -1)
        ink, _log = layout.get_pixel_extents()
        cr.set_source_rgba(1, 1, 1, 1)
        cr.move_to(0, -min(ink.y, 3))
        PangoCairo.show_layout(cr, layout)
        surf.flush()
        buf = surf.get_data()
        stride = surf.get_stride()
        for ry in range(self.h):
            if y + ry >= self.h:
                break
            row_off = ry * stride
            for rx in range(box_w):
                if buf[row_off + rx] > 110:
                    self.set(x + rx, y + ry, v)
        return ink.height

    def _fallback_text(self, x: int, y: int, s: str, box_w: int, v: int, center: bool, align: str) -> int:
        """BDF stand-in for ``pango_text`` when PangoCairo is missing: wraps / truncates
        to the box instead of spilling across the screen. Returns the drawn height."""
        f = font("5x8")
        y = max(0, y)
        lines = [ln for ln in wrap(s, box_w) if ln] or [""]
        max_lines = max(1, (self.h - y) // f.height)
        lines = lines[:max_lines]
        right = has_rtl(s) if align == "auto" else (align == "right")
        sub = Canvas(box_w, f.height * len(lines))
        for i, ln in enumerate(lines):
            while ln and f.text_width(ln) > box_w:
                ln = ln[:-1]
            tw = f.text_width(ln)
            lx = (box_w - tw) // 2 if center else ((box_w - tw) if right else 0)
            sub.text(lx, i * f.height, ln, "5x8")
        for yy in range(sub.h):
            for xx in range(sub.w):
                if sub.px[yy * sub.w + xx]:
                    self.set(x + xx, y + yy, v)
        return sub.h

    # -- export -------------------------------------------------------------
    def to_bits(self) -> bytes:
        """Row-major packed bits, MSB first (for IPC/GUI preview)."""
        out = bytearray((self.w * self.h + 7) // 8)
        for i, p in enumerate(self.px):
            if p:
                out[i >> 3] |= 0x80 >> (i & 7)
        return bytes(out)

    @classmethod
    def from_bits(cls, data: bytes, width: int = WIDTH, height: int = HEIGHT) -> "Canvas":
        c = cls(width, height)
        for i in range(width * height):
            if data[i >> 3] & (0x80 >> (i & 7)):
                c.px[i] = 1
        return c

    def to_ascii(self) -> str:
        return "\n".join(
            "".join("#" if self.px[y * self.w + x] else "." for x in range(self.w)) for y in range(self.h)
        )


def wrap(text: str, max_px: int, fnt: str = "5x8") -> list[str]:
    """Greedy word-wrap to a pixel width; hard-breaks words that are too long."""
    f = font(fnt)
    lines: list[str] = []
    for para in text.splitlines() or [""]:
        cur = ""
        for word in para.split():
            cand = f"{cur} {word}" if cur else word
            if f.text_width(cand) <= max_px:
                cur = cand
                continue
            if cur:
                lines.append(cur)
            while f.text_width(word) > max_px:
                cut = len(word)
                while cut > 1 and f.text_width(word[:cut]) > max_px:
                    cut -= 1
                lines.append(word[:cut])
                word = word[cut:]
            cur = word
        lines.append(cur)
    while lines and lines[-1] == "":
        lines.pop()
    return lines


def pango_available() -> bool:
    """True when PangoCairo can be used for shaped (Arabic / RTL / Unicode) text."""
    return _pango_context() is not None


@lru_cache(maxsize=1)
def _pango_context():
    try:
        import cairo
        import gi

        gi.require_version("Pango", "1.0")
        gi.require_version("PangoCairo", "1.0")
        from gi.repository import Pango, PangoCairo

        opts = cairo.FontOptions()
        opts.set_antialias(cairo.Antialias.NONE)
        opts.set_hint_style(cairo.HintStyle.FULL)
        return Pango, PangoCairo, cairo, opts
    except Exception:
        return None


def has_rtl(text: str) -> bool:
    """Return True if ``text`` contains any Arabic/Hebrew/RTL characters."""
    for ch in text:
        cp = ord(ch)
        if (0x0590 <= cp <= 0x08FF) or (0xFB1D <= cp <= 0xFDFF) or (0xFE70 <= cp <= 0xFEFF):
            return True
    return False


def _first_strong_is_rtl(text: str) -> bool:
    """Return True if the first directional character in ``text`` is RTL."""
    for ch in text:
        cp = ord(ch)
        if (0x0590 <= cp <= 0x08FF) or (0xFB1D <= cp <= 0xFDFF) or (0xFE70 <= cp <= 0xFEFF):
            return True
        if ("A" <= ch <= "Z") or ("a" <= ch <= "z") or (0x00C0 <= cp <= 0x02AF):
            return False
    return False


def needs_complex_shaping(text: str, fnt: str = "5x8") -> bool:
    """Return True if ``text`` has RTL/Arabic characters or glyphs outside the BDF font."""
    if has_rtl(text):
        return True
    f = font(fnt)
    for ch in text:
        if ch in ("\n", "\r", "\t"):
            continue
        if ord(ch) not in f.glyphs:
            return True
    return False


def pango_wrap(text: str, max_px: int, font_desc: str = "Noto Sans Arabic UI Bold 8") -> list[str]:
    """Word-wrap ``text`` using Pango's Unicode/Arabic line breaker."""
    ctx = _pango_context()
    if ctx is None:
        return wrap(text, max_px)
    Pango, PangoCairo, cairo, opts = ctx
    surf = cairo.ImageSurface(cairo.FORMAT_A8, 8, 8)
    cr = cairo.Context(surf)
    layout = PangoCairo.create_layout(cr)
    PangoCairo.context_set_font_options(layout.get_context(), opts)
    layout.set_width(max_px * Pango.SCALE)
    layout.set_wrap(Pango.WrapMode.WORD_CHAR)
    layout.set_auto_dir(True)
    layout.set_font_description(Pango.FontDescription(font_desc))
    layout.set_text(text, -1)
    raw = text.encode("utf-8")
    out: list[str] = []
    for i in range(layout.get_line_count()):
        ln = layout.get_line_readonly(i)
        s = raw[ln.start_index : ln.start_index + ln.length].decode("utf-8", errors="replace").strip()
        if s:
            out.append(s)
    return out
