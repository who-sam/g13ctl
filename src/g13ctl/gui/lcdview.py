"""Dot-matrix preview of the G13's 160x43 LCD as a Qt Quick item.

Frames arrive as the daemon's IPC format: row-major packed bits, MSB first.
With 160 columns that is 20 bytes per row, which is already 32-bit aligned, so
the bytes are a valid ``QImage.Format_Mono`` buffer and need no unpacking.
"""

from __future__ import annotations

from PySide6.QtCore import Property, QByteArray, QRectF, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtQuick import QQuickPaintedItem

from ..lcd.canvas import HEIGHT, WIDTH

ROW_BYTES = WIDTH // 8
FRAME_BYTES = ROW_BYTES * HEIGHT


class LcdView(QQuickPaintedItem):
    frameChanged = Signal()
    tintChanged = Signal()
    backgroundColorChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._frame = QByteArray(bytes(FRAME_BYTES))
        self._image = self._make_image(bytes(FRAME_BYTES))
        self._tint = QColor("#5aff6e")
        self._bg = QColor("#0b0c0e")
        self.setAntialiasing(False)

    def _make_image(self, data: bytes) -> QImage:
        if len(data) < FRAME_BYTES:
            data = data + bytes(FRAME_BYTES - len(data))
        img = QImage(bytes(data[:FRAME_BYTES]), WIDTH, HEIGHT, ROW_BYTES, QImage.Format.Format_Mono).copy()
        return img

    def _recolor(self) -> None:
        off = QColor(self._tint)
        off.setAlphaF(0.07)
        self._image.setColorTable([off.rgba(), self._tint.rgba()])

    # -- properties ------------------------------------------------------------
    def _get_frame(self) -> QByteArray:
        return self._frame

    def _set_frame(self, value: QByteArray) -> None:
        self._frame = QByteArray(value)
        self._image = self._make_image(bytes(value.data()))
        self._recolor()
        self.frameChanged.emit()
        self.update()

    frame = Property(QByteArray, _get_frame, _set_frame, notify=frameChanged)

    def _get_tint(self) -> QColor:
        return self._tint

    def _set_tint(self, c: QColor) -> None:
        c = QColor(c)
        # A near-black backlight would make the preview invisible; keep it readable.
        if c.valueF() < 0.35:
            c = QColor.fromHsvF(max(0.0, c.hsvHueF()), c.hsvSaturationF(), 0.35)
        if c != self._tint:
            self._tint = c
            self._recolor()
            self.tintChanged.emit()
            self.update()

    tint = Property(QColor, _get_tint, _set_tint, notify=tintChanged)

    def _get_bg(self) -> QColor:
        return self._bg

    def _set_bg(self, c: QColor) -> None:
        self._bg = QColor(c)
        self.backgroundColorChanged.emit()
        self.update()

    backgroundColor = Property(QColor, _get_bg, _set_bg, notify=backgroundColorChanged)

    # -- painting --------------------------------------------------------------
    def paint(self, p: QPainter) -> None:
        w, h = self.width(), self.height()
        scale = min(w / WIDTH, h / HEIGHT)
        if scale <= 0:
            return
        dw, dh = WIDTH * scale, HEIGHT * scale
        ox, oy = (w - dw) / 2, (h - dh) / 2
        p.fillRect(QRectF(0, 0, w, h), self._bg)
        glow = QColor(self._tint)
        glow.setAlphaF(0.06)
        p.fillRect(QRectF(ox, oy, dw, dh), glow)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        p.drawImage(QRectF(ox, oy, dw, dh), self._image)
        if scale >= 3:
            # Thin gaps between dots give the dot-matrix look.
            pen = QPen(self._bg)
            pen.setWidthF(max(0.6, scale * 0.14))
            p.setPen(pen)
            for x in range(1, WIDTH):
                fx = ox + x * scale
                p.drawLine(int(fx), int(oy), int(fx), int(oy + dh))
            for y in range(1, HEIGHT):
                fy = oy + y * scale
                p.drawLine(int(ox), int(fy), int(ox + dw), int(fy))
