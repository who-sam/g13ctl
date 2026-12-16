"""Write frames to the G13 LCD through hidraw.

Report format (output report 0x03, 992 bytes):
  byte 0       report id 0x03
  bytes 1..31  header, zero
  bytes 32..   960 bytes of pixels: 160 columns x 6 pages of 8 vertical pixels.
               byte index = 32 + x + (y // 8) * 160, bit = y % 8 (LSB = top).
Only 43 of the 48 rows are physically visible.
"""

from __future__ import annotations

import os

from .canvas import HEIGHT, WIDTH, Canvas

REPORT_ID = 0x03
HEADER_LEN = 32
REPORT_LEN = HEADER_LEN + 960


def pack(canvas: Canvas) -> bytes:
    buf = bytearray(REPORT_LEN)
    buf[0] = REPORT_ID
    px = canvas.px
    for y in range(min(HEIGHT, canvas.h)):
        base = HEADER_LEN + (y >> 3) * WIDTH
        bit = 1 << (y & 7)
        row = y * canvas.w
        for x in range(min(WIDTH, canvas.w)):
            if px[row + x]:
                buf[base + x] |= bit
    return bytes(buf)


class LCD:
    def __init__(self, hidraw_path: str):
        self.path = hidraw_path
        self.fd = os.open(hidraw_path, os.O_WRONLY | os.O_CLOEXEC)
        self._last: bytes | None = None

    def show(self, canvas: Canvas, force: bool = False) -> bool:
        """Send the frame if it changed. Returns True if written."""
        data = pack(canvas)
        if not force and data == self._last:
            return False
        os.write(self.fd, data)
        self._last = data
        return True

    def close(self) -> None:
        try:
            os.close(self.fd)
        except OSError:
            pass
