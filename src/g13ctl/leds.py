"""G13 LEDs via HID feature reports (hidraw) and sysfs.

Hardware notes (Logitech G13 046d:c21c):
- Report 0x07 ([0x07, R, G, B, 0x00]): single shared RGB backlight zone that
  illuminates both the G-keys and the LCD together. Brightness is controlled by
  scaling the R, G, B channels (0..255).
- Report 0x05 ([0x05, mask, 0x00, 0x00, 0x00]): M1 (bit 0), M2 (bit 1),
  M3 (bit 2), MR (bit 3) fixed-color indicator LEDs (1-bit on/off only).
"""

from __future__ import annotations

import fcntl
import logging
import os

log = logging.getLogger(__name__)


def _hidiocsfeature(length: int) -> int:
    return (3 << 30) | (length << 16) | (ord("H") << 8) | 0x06


class LEDs:
    def __init__(self, leds: dict[str, str], hidraw_path: str | None = None):
        self.leds = leds
        self.hidraw_path = hidraw_path
        self.backlight_on = True
        self.brightness: int = 100  # 0..100 %
        self.color: tuple[int, int, int] = (90, 255, 110)
        self.m_mask: int = 0
        self._warned = False        # RGB backlight unreachable
        self._sysfs_warned = False  # first sysfs write failure (debug)

    def _feature_report(self, data: bytes) -> bool:
        if not self.hidraw_path:
            return False
        try:
            fd = os.open(self.hidraw_path, os.O_RDWR | os.O_CLOEXEC)
            try:
                buf = bytearray(data)
                fcntl.ioctl(fd, _hidiocsfeature(len(buf)), buf)
                return True
            finally:
                os.close(fd)
        except OSError:
            return False

    def _write_sysfs(self, led: str, attr: str, value: str) -> bool:
        d = self.leds.get(led)
        if not d:
            return False
        try:
            with open(os.path.join(d, attr), "w") as f:
                f.write(value)
            return True
        except OSError as e:
            if not self._sysfs_warned:
                log.debug("sysfs LED write %s/%s failed: %s", led, attr, e)
                self._sysfs_warned = True
            return False

    def _max_brightness(self, led: str, default: int = 255) -> int:
        d = self.leds.get(led)
        if d:
            try:
                with open(os.path.join(d, "max_brightness")) as f:
                    v = int(f.read().strip())
                if v > 0:
                    return v
            except (OSError, ValueError):
                pass
        return default

    def _apply_rgb(self) -> None:
        if not self.leds and not self.hidraw_path:
            return
        scale = (self.brightness / 100.0) if self.backlight_on else 0.0
        r = max(0, min(255, round(self.color[0] * scale)))
        g = max(0, min(255, round(self.color[1] * scale)))
        b = max(0, min(255, round(self.color[2] * scale)))
        ok_hid = self._feature_report(bytes([0x07, r, g, b, 0x00]))
        ok_sys = self._write_sysfs("kbd_backlight", "multi_intensity", f"{self.color[0]} {self.color[1]} {self.color[2]}")
        if ok_sys:
            mx = self._max_brightness("kbd_backlight")
            raw_br = max(0, min(mx, round(mx * scale)))
            self._write_sysfs("kbd_backlight", "brightness", str(raw_br))
        elif not ok_hid and not self._warned:
            log.warning("cannot control G13 RGB backlight via hidraw or sysfs")
            self._warned = True

    def set_color(self, rgb: tuple[int, int, int]) -> None:
        self.color = (int(rgb[0]) & 255, int(rgb[1]) & 255, int(rgb[2]) & 255)
        self._apply_rgb()

    def set_brightness(self, pct: int) -> None:
        self.brightness = max(0, min(100, int(pct)))
        self._apply_rgb()

    def set_backlight(self, on: bool) -> None:
        self.backlight_on = bool(on)
        self._apply_rgb()

    def toggle_backlight(self) -> bool:
        self.set_backlight(not self.backlight_on)
        return self.backlight_on

    def _apply_m_mask(self) -> None:
        self._feature_report(bytes([0x05, self.m_mask & 0x0F, 0x00, 0x00, 0x00]))
        for i in range(3):
            led = f"macro_preset_{i + 1}"
            on = str(self._max_brightness(led, 1)) if (self.m_mask & (1 << i)) else "0"
            self._write_sysfs(led, "brightness", on)
        mr_on = str(self._max_brightness("macro_record", 1)) if (self.m_mask & 0x08) else "0"
        self._write_sysfs("macro_record", "brightness", mr_on)

    def set_m(self, slot: int | None) -> None:
        """Light M1..M3 for slot 0..2 (None = all off), preserving MR bit."""
        mr_bit = self.m_mask & 0x08
        slot_bit = (1 << slot) if slot in (0, 1, 2) else 0
        self.m_mask = mr_bit | slot_bit
        self._apply_m_mask()

    def set_mr(self, on: bool) -> None:
        if on:
            self.m_mask |= 0x08
        else:
            self.m_mask &= ~0x08
        self._apply_m_mask()
