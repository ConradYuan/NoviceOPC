"""The illumination shape, drawn as the intensity the kernel actually samples.

The plot is in sigma units: the centre is the optical axis and the dashed circle is the pupil edge (sigma = 1). The
intensity is evaluated with the same `source(sx, sy)` the imager calls, so what is on screen is what the SOCS kernels
are built from -- for Gaussian and freeform sources too, not just the analytic rings.

For the freeform (`pixel`) kind the plot is also the editor: left-click or drag paints the current brush intensity into
a cell, right-click or drag erases it to zero. The preview follows every cell; the heavier rebuild of the imaging
kernels is debounced by the panel until the brush has been still for a moment (neither every click nor every release
triggers it on its own)."""
from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
from numpy.typing import NDArray
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPalette, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ...kernel.optics import Source as KernelSource
from ...process.source import Source, as_source

RESOLUTION = 150
LIMIT = 1.12                    # half-width of the sigma axes; the pupil circle (sigma = 1) sits just inside
PAD = 10.0
BACKGROUND = QColor(14, 18, 26)
PUPIL_COLOR = QColor(225, 235, 255, 150)
AXIS_COLOR = QColor(190, 200, 220, 65)
CELL_COLOR = QColor(210, 220, 240, 50)
BORDER_COLOR = QColor(120, 130, 150, 130)


def _lut() -> NDArray[np.uint8]:
    """256-entry colour map, dark navy to cyan to warm white: readable on either theme because the plot is dark."""
    stops = [(0.00, (14, 18, 26)), (0.30, (24, 62, 128)), (0.60, (0, 150, 200)),
             (0.82, (250, 200, 60)), (1.00, (255, 246, 220))]
    positions = np.array([s[0] for s in stops], dtype=float)
    xs = np.linspace(0.0, 1.0, 256)
    out = np.zeros((256, 4), dtype=np.uint8)
    for ch in range(3):
        values = np.array([s[1][ch] for s in stops], dtype=float)
        out[:, ch] = np.clip(np.interp(xs, positions, values) + 0.5, 0.0, 255.0).astype(np.uint8)
    out[:, 3] = 255
    return out


_LUT = _lut()


class SourceView(QWidget):
    """Pupil-plane source intensity, with point-and-paint editing for the freeform pixel kind."""

    pixelsEdited = Signal()        # a cell changed: update preview / panel state
    editCommitted = Signal()       # mouse released: lets the panel count its settle delay from here

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.source: Source | None = None
        self._intensity: NDArray[np.float32] | None = None
        self._image: QImage | None = None
        self._painting = False
        self._value = 1.0
        self.brush = 1.0
        self._changed = False
        self.setFixedHeight(186)
        self.setMinimumWidth(180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_brush(self, value: float) -> None:
        """Intensity the left button paints into a cell (0..1); right-click always erases to 0."""
        self.brush = min(1.0, max(0.0, float(value)))

    def set_source(self, source: KernelSource | None) -> None:
        self.source = None if source is None else as_source(source)
        self._intensity = None
        self._image = None
        self._painting = False
        self._changed = False
        self.update()

    # ------------------------------------------------------------------ data -> picture
    def intensity(self) -> NDArray[np.float32] | None:
        """The source intensity on a square sigma grid; row 0 is the lowest sy, matching screen-up coordinates."""
        if self.source is None:
            return None
        if self._intensity is None:
            axis = np.linspace(-LIMIT, LIMIT, RESOLUTION)
            sx, sy = np.meshgrid(axis, axis)
            values = np.asarray(self.source(sx, sy), dtype=float)
            self._intensity = np.clip(values, 0.0, 1.0).astype(np.float32)
        return self._intensity

    def _ensure_image(self) -> None:
        if self._image is not None:
            return
        values = self.intensity()
        if values is None:
            return
        idx = np.clip(values * 255.0 + 0.5, 0, 255).astype(np.uint8)
        rgba = np.ascontiguousarray(_LUT[idx[::-1]])      # row 0 of the image is the highest sy
        h, w = rgba.shape[:2]
        self._image = QImage(rgba.tobytes(), w, h, w * 4, QImage.Format.Format_RGBA8888).copy()

    def _plot_rect(self) -> QRectF:
        side = max(1.0, min(self.width(), self.height()) - 2.0 * PAD)
        return QRectF(0.5 * (self.width() - side), 0.5 * (self.height() - side), side, side)

    @staticmethod
    def _to_screen(sx: float, sy: float, rect: QRectF) -> QPointF:
        return QPointF(rect.left() + (sx + LIMIT) / (2.0 * LIMIT) * rect.width(),
                       rect.bottom() - (sy + LIMIT) / (2.0 * LIMIT) * rect.height())

    # ------------------------------------------------------------------ painting
    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), self.palette().color(QPalette.ColorRole.Window))
        rect = self._plot_rect()
        self._ensure_image()
        painter.fillRect(rect, BACKGROUND)
        if self._image is not None:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawImage(rect, self._image, QRectF(0.0, 0.0, float(self._image.width()),
                                                        float(self._image.height())))
        centre = rect.center()
        painter.setPen(QPen(AXIS_COLOR, 1.0))
        painter.drawLine(QPointF(rect.left(), centre.y()), QPointF(rect.right(), centre.y()))
        painter.drawLine(QPointF(centre.x(), rect.top()), QPointF(centre.x(), rect.bottom()))
        radius = rect.width() / (2.0 * LIMIT)
        painter.setPen(QPen(PUPIL_COLOR, 1.1, Qt.PenStyle.DashLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(centre, radius, radius)
        if self.source is not None and self.source.kind == "pixel":
            n = self.source.pixel_n
            if 2 <= n <= 25:                       # denser grids would turn the plot into a grey mesh
                painter.setPen(QPen(CELL_COLOR, 1.0))
                for k in range(1, n):
                    s = -1.0 + 2.0 * k / n
                    painter.drawLine(self._to_screen(s, -1.0, rect), self._to_screen(s, 1.0, rect))
                    painter.drawLine(self._to_screen(-1.0, s, rect), self._to_screen(1.0, s, rect))
        painter.setPen(QPen(BORDER_COLOR, 1.0))
        painter.drawRect(rect)
        painter.end()

    # ------------------------------------------------------------------ pixel editing
    def _cell_at(self, pos: QPointF) -> tuple[int, int, int] | None:
        src = self.source
        if src is None or src.kind != "pixel":
            return None
        n = src.pixel_n
        if n < 2:
            return None
        rect = self._plot_rect()
        if not rect.contains(pos):
            return None
        sx = -LIMIT + (pos.x() - rect.left()) / rect.width() * 2.0 * LIMIT
        sy = -LIMIT + (rect.bottom() - pos.y()) / rect.height() * 2.0 * LIMIT
        if abs(sx) > 1.0 or abs(sy) > 1.0:
            return None
        i = min(n - 1, max(0, int(math.floor((sx + 1.0) * 0.5 * n))))
        j = min(n - 1, max(0, int(math.floor((sy + 1.0) * 0.5 * n))))
        cx = -1.0 + (i + 0.5) * 2.0 / n
        cy = -1.0 + (j + 0.5) * 2.0 / n
        if math.hypot(cx, cy) > 1.0:          # a cell centred outside the pupil can never light: the source masks it
            return None
        return i, j, n

    def _paint(self, pos: QPointF, value: float) -> None:
        src = self.source
        cell = self._cell_at(pos)
        if src is None or cell is None:
            return
        i, j, n = cell
        idx = j * n + i
        pixels = list(src.pixels)
        if abs(pixels[idx] - value) <= 1e-9:
            return
        pixels[idx] = value
        self.source = replace(src, pixels=tuple(pixels))
        self._intensity = None
        self._image = None
        self._changed = True
        self.update()
        self.pixelsEdited.emit()

    def mousePressEvent(self, ev) -> None:
        src = self.source
        if src is None or src.kind != "pixel":
            return
        if ev.button() == Qt.MouseButton.LeftButton:
            value = self.brush
        elif ev.button() == Qt.MouseButton.RightButton:
            value = 0.0
        else:
            return
        self._painting = True
        self._value = value
        self._changed = False
        self._paint(ev.position(), value)
        ev.accept()

    def mouseMoveEvent(self, ev) -> None:
        if not self._painting:
            return
        self._paint(ev.position(), self._value)
        ev.accept()

    def mouseReleaseEvent(self, ev) -> None:
        if not self._painting:
            return
        self._painting = False
        ev.accept()
        if self._changed:
            self._changed = False
            self.editCommitted.emit()
