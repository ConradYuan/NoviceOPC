"""The preview canvas: aerial image, printed contour, target and mask outlines, fragment handles, drag and draw."""
from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFontMetrics,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QWheelEvent,
)
from PySide6.QtWidgets import QWidget

from ..kernel.geometry import Polygon
from ..kernel.resist import extract_contours
from ..preview import MAX_BIAS, PreviewEngine, ViewTransform, drag_delta, fragment_layers, fragment_segments, hit_test
from ..preview.engine import Frame
from .colors import epe_color
from .i18n import tr

Layer = tuple[int, int]

HANDLE_PX = 8.0          # pick radius in screen pixels
MIN_SCALE, MAX_SCALE = 0.02, 40.0
GHOST_COLOR = QColor(255, 120, 200)


def _lut() -> np.ndarray:
    """Dark navy (no light) -> near white (full intensity), as RGBA rows."""
    lo = np.array([10.0, 14.0, 26.0])
    hi = np.array([244.0, 247.0, 252.0])
    rgb = (lo + (hi - lo) * np.linspace(0.0, 1.0, 256)[:, None]).astype(np.uint8)
    out = np.empty((256, 4), np.uint8)
    out[:, :3] = rgb
    out[:, 3] = 255
    return out


_LUT = _lut()


class PreviewCanvas(QWidget):
    """Draws a :class:`Frame` and turns mouse / keyboard input into fragment deltas."""

    frameRendered = Signal(object)
    selectionChanged = Signal(object)
    rectangleDrawn = Signal(float, float, float, float)     # world coordinates of the drawn box
    correctionCommitted = Signal(str)                       # 'drag' | 'nudge': a fragment shift the user finished

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(400, 280)      # small enough that the canvas + the inspector dock fit a short window
        self.engine: PreviewEngine | None = None
        self.frame: Frame | None = None
        self.contours: list[Polygon] = []
        self.layers: dict[Layer, list[Polygon]] = {}     # the whole layout, not only what is simulated
        self.visible: set[Layer] = set()
        self.ghost: list[Polygon] = []                   # a reference mask to compare against, drawn dashed
        self.view = ViewTransform(1.0, (0.0, 0.0), (0.0, 0.0))
        self.selected: int | None = None
        # The three products of one simulation, each drawn as its own layer when its switch is on. Hiding the mask
        # also stops picking: the handles live on mask edges, so there is nothing to grab.
        self.show_target = True
        self.show_mask = True
        self.show_contour = True
        self.mode = "edit"                      # 'edit' | 'draw'
        self.busy_text: str | None = None       # shown over the picture while a new case is being prepared
        self._image: QImage | None = None
        self._drag: tuple[int, np.ndarray, float] | None = None        # (index, grab px, delta at grab)
        self._pan: np.ndarray | None = None
        self._draw_start: np.ndarray | None = None
        self._draw_now: np.ndarray | None = None
        self._auto_fit = True                  # keep fitting until the user zooms or pans
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._render)

    # ------------------------------------------------------------------ engine plumbing
    def require_engine(self) -> PreviewEngine:
        """The engine on screen. Raises when no case has been loaded yet."""
        if self.engine is None:
            raise RuntimeError("no case has been loaded yet")
        return self.engine

    def set_engine(self, engine: PreviewEngine) -> None:
        self.engine = engine
        self.selected = None
        self._drag = None
        self.frame = None
        self.contours = []
        self.ghost = []                     # a new layout makes every earlier mask meaningless
        self.selectionChanged.emit(None)
        self.fit()

    def set_ghost(self, mask: list[Polygon] | None) -> None:
        """Outline a reference mask on top of the current one, so before and after sit in the same picture."""
        self.ghost = list(mask) if mask else []
        self.update()

    def set_layers(self, layers: dict[Layer, list[Polygon]], visible: set[Layer]) -> None:
        """Tell the canvas about the whole layout and which of its layers to draw."""
        self.layers = layers
        self.visible = set(visible)
        self.update()

    def set_result_layers(self, target: bool, mask: bool, contour: bool) -> None:
        """Show or hide the derived layers: the target, the corrected mask, and the contour the mask prints."""
        self.show_target, self.show_mask, self.show_contour = target, mask, contour
        if not mask and self.selected is not None:
            self.selected = None
            self.selectionChanged.emit(None)
        self.update()

    def set_visible(self, visible: set[Layer]) -> None:
        self.visible = set(visible)
        if self.selected is not None and not self._drawn_frags()[self.selected]:
            self.selected = None
            self.selectionChanged.emit(None)
        self.update()

    def fit(self) -> None:
        if self.engine is None:
            return
        x0, x1, y0, y1 = self.engine.grid.extent
        w, h = max(self.width(), 1), max(self.height(), 1)
        scale = min(w / (x1 - x0), h / (y1 - y0)) * 0.95
        self.view = ViewTransform(scale, (0.5 * (x0 + x1), 0.5 * (y0 + y1)), (0.5 * w, 0.5 * h))
        self._auto_fit = True
        self.update()

    def request_render(self) -> None:
        """Render on the next event-loop turn, so a burst of mouse moves costs one frame."""
        if self.engine is not None and not self._timer.isActive():
            self._timer.start()

    @property
    def rendering(self) -> bool:
        """True while a requested render is still waiting for the event loop (a lesson rail waits for this)."""
        return self._timer.isActive()

    def render_now(self) -> None:
        if self.engine is not None:
            self._render()

    def _render(self) -> None:
        eng = self.require_engine()
        frame = eng.render()
        self.frame = frame
        region = "dark" if eng.pm.tone == "clear_field" else "bright"
        self.contours = extract_contours(frame.field, frame.grid, frame.level, region)
        idx = np.clip(frame.aerial * 255.0 + 0.5, 0, 255).astype(np.uint8)
        buf = np.ascontiguousarray(_LUT[idx][::-1])                  # row 0 of the image = highest y
        h, w = buf.shape[:2]
        self._image = QImage(buf.tobytes(), w, h, w * 4, QImage.Format.Format_RGBA8888).copy()
        self.update()
        self.frameRendered.emit(frame)

    # ------------------------------------------------------------------ painting
    def _path(self, polys: Sequence[Polygon]) -> QPainterPath:
        path = QPainterPath()
        for p in polys:
            for ring in [p.outer] + list(p.holes):
                pts = self.view.to_screen(ring)
                path.moveTo(QPointF(*pts[0]))
                for q in pts[1:]:
                    path.lineTo(QPointF(*q))
                path.closeSubpath()
        return path

    def _drawn(self, polys: Sequence[Polygon]) -> list[Polygon]:
        return [q for q in polys if q.key in self.visible]

    def _drawn_frags(self) -> np.ndarray:
        """Boolean mask over the fragments: True where the fragment's layer is being drawn."""
        eng = self.require_engine()
        if not self.visible or not self.show_mask:
            return np.zeros(len(eng.fl.frags), bool)
        return np.array([key in self.visible for key in fragment_layers(eng.fl)], bool)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.fillRect(self.rect(), QColor(12, 14, 20))
        if self.frame is None or self._image is None:
            p.setPen(QColor(160, 165, 180))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, tr("canvas.empty"))
            return
        frame, eng = self.frame, self.require_engine()
        x0, x1, y0, y1 = frame.grid.extent
        tl, br = self.view.to_screen((x0, y1)), self.view.to_screen((x1, y0))
        target = QRectF(QPointF(*tl), QPointF(*br))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.drawImage(target, self._image, QRectF(0, 0, self._image.width(), self._image.height()))

        p.setPen(QPen(QColor(120, 130, 150), 1.0, Qt.PenStyle.DotLine))
        p.drawRect(target)
        if self.show_contour:
            p.setPen(QPen(QColor(0, 215, 255), 1.8))
            p.drawPath(self._path(self.contours))

        # Layers that are drawn but not simulated: reference outlines only, nothing is printed for them.
        simulated = {q.key for q in eng.target}
        reference = [q for key, polys in self.layers.items() if key in self.visible and key not in simulated
                     for q in polys]
        if reference:
            p.setPen(QPen(QColor(110, 120, 140), 1.0))
            p.drawPath(self._path(reference))

        if self.show_target:
            p.setPen(QPen(QColor(210, 215, 225), 1.0, Qt.PenStyle.DashLine))
            p.drawPath(self._path(self._drawn(eng.fl.polys)))
        if self.show_mask:
            p.setPen(QPen(QColor(255, 176, 40), 1.4))
            p.drawPath(self._path(self._drawn(frame.mask)))
            self._paint_handles(p, eng, frame)
        if self.show_mask and eng.fixed_mask is not None:
            self._paint_label(p, QPointF(8.0, 28.0), tr("canvas.fixed"), QColor(255, 220, 150))
        if self.ghost:
            p.setPen(QPen(GHOST_COLOR, 1.2, Qt.PenStyle.DashDotLine))
            p.drawPath(self._path(self.ghost))
            self._paint_label(p, QPointF(8.0, 6.0), tr("canvas.ghost"), GHOST_COLOR)
        if eng.assists:
            # The bars are part of the mask, so they are drawn as the mask; this only says how many of those shapes
            # are not something the user can drag or measure.
            self._paint_label(p, QPointF(8.0, self.height() - 26.0),
                              tr("canvas.assists").format(n=len(eng.assists)), QColor(255, 200, 120))
        if self._draw_start is not None and self._draw_now is not None:
            a, b = self.view.to_screen(self._draw_start), self.view.to_screen(self._draw_now)
            p.setPen(QPen(QColor(255, 255, 255), 1.2, Qt.PenStyle.DashLine))
            p.drawRect(QRectF(QPointF(*a), QPointF(*b)))
        if self.busy_text:
            p.fillRect(self.rect(), QColor(12, 14, 20, 170))
            p.setPen(QColor(235, 240, 250))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.busy_text)

    def _label_box(self, metrics: QFontMetrics, text: str, at: QPointF) -> QRectF:
        """Where a caption goes: as wide as its text, and never outside the canvas."""
        width = metrics.horizontalAdvance(text) + 12.0
        height = metrics.height() + 4.0
        left = min(max(at.x(), 4.0), max(4.0, self.width() - width - 4.0))
        top = min(max(at.y(), 4.0), max(4.0, self.height() - height - 4.0))
        return QRectF(left, top, width, height)

    def _paint_label(self, p: QPainter, at: QPointF, text: str, color: QColor) -> None:
        """Draw a caption on a dark pill, kept inside the canvas.

        The aerial image behind it runs from near black to near white, so text drawn straight onto it vanishes on a
        bright field -- a white caption over a bright field was unreadable. The clamp also keeps the caption on screen
        when the edge it belongs to sits at the border."""
        box = self._label_box(p.fontMetrics(), text, at)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(12, 14, 20, 205))
        p.drawRoundedRect(box, 4.0, 4.0)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(color)
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_handles(self, p: QPainter, eng: PreviewEngine, frame: Frame) -> None:
        if eng.fixed_mask is not None:
            return                                   # a corrected mask that is not fragment shifts cannot be dragged
        seg = self.view.to_screen(fragment_segments(eng.fl, eng.deltas))
        epe, drawn = frame.epe, self._drawn_frags()
        for i, s in enumerate(seg):
            if not drawn[i]:
                continue
            chosen = i == self.selected
            p.setPen(QPen(QColor(235, 70, 60) if chosen else epe_color(epe[i]), 3.0 if chosen else 1.6))
            p.drawLine(QPointF(*s[0]), QPointF(*s[1]))
        if self.selected is not None:
            mid = seg[self.selected].mean(axis=0)
            text = f"{eng.deltas[self.selected]:+.1f} nm  EPE {epe[self.selected]:+.2f} nm"
            self._paint_label(p, QPointF(mid[0] + 10.0, mid[1] - 24.0), text, QColor(255, 255, 255))

    # ------------------------------------------------------------------ interaction
    def _pick(self, pos) -> int | None:
        if self.engine is None or self.engine.fixed_mask is not None:
            return None
        shown = np.flatnonzero(self._drawn_frags())
        if not len(shown):
            return None
        seg = fragment_segments(self.engine.fl, self.engine.deltas)[shown]
        hit = hit_test(seg, self.view, (pos.x(), pos.y()), HANDLE_PX)
        return None if hit is None else int(shown[hit])

    def mousePressEvent(self, ev: QMouseEvent) -> None:
        pos = ev.position()
        if ev.button() == Qt.MouseButton.LeftButton:
            if self.mode == "draw":
                self._draw_start = self.view.to_world((pos.x(), pos.y()))
                self._draw_now = self._draw_start
            else:
                idx = self._pick(pos)
                self.selected = idx
                self.selectionChanged.emit(idx)
                if idx is not None:
                    self._drag = (idx, np.array([pos.x(), pos.y()]), float(self.require_engine().deltas[idx]))
        elif ev.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton):
            self._pan = np.array([pos.x(), pos.y()])
        self.update()

    def mouseMoveEvent(self, ev: QMouseEvent) -> None:
        pos = ev.position()
        if self._drag is not None:
            eng = self.require_engine()
            idx, grab, d0 = self._drag
            n = eng.fl.normals()[idx]
            value = float(np.clip(d0 + drag_delta(self.view, n, grab, (pos.x(), pos.y())), -MAX_BIAS, MAX_BIAS))
            eng.set_delta(idx, value)
            self.request_render()
        elif self._pan is not None:
            d = np.array([pos.x(), pos.y()]) - self._pan
            self._pan = np.array([pos.x(), pos.y()])
            v = self.view
            self.view = ViewTransform(v.scale, v.world_anchor, (v.screen_anchor[0] + d[0], v.screen_anchor[1] + d[1]))
            self._auto_fit = False
            self.update()
        elif self._draw_start is not None:
            self._draw_now = self.view.to_world((pos.x(), pos.y()))
            self.update()

    def mouseReleaseEvent(self, ev: QMouseEvent) -> None:
        if ev.button() == Qt.MouseButton.LeftButton:
            if self._drag is not None:
                self._drag = None
                self.correctionCommitted.emit("drag")
            if self._draw_start is not None:
                a, b = self._draw_start, self._draw_now if self._draw_now is not None else self._draw_start
                self._draw_start = self._draw_now = None
                if np.hypot(*(b - a)) > self.require_engine().grid.pixel:
                    self.add_rectangle(float(a[0]), float(a[1]), float(b[0]), float(b[1]))
                self.update()
        elif ev.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton):
            self._pan = None

    def wheelEvent(self, ev: QWheelEvent) -> None:
        pos = ev.position()
        factor = 1.15 if ev.angleDelta().y() > 0 else 1.0 / 1.15
        self.zoom(factor, (pos.x(), pos.y()))

    def zoom(self, factor: float, cursor_px: tuple[float, float]) -> None:
        v = self.view
        scale = float(np.clip(v.scale * factor, MIN_SCALE, MAX_SCALE))
        w = self.view.to_world(cursor_px)
        self.view = ViewTransform(scale,
                                 (w[0] - (cursor_px[0] - v.screen_anchor[0]) / scale,
                                  w[1] - (v.screen_anchor[1] - cursor_px[1]) / scale),
                                 v.screen_anchor)
        self._auto_fit = False
        self.update()

    def add_rectangle(self, x0: float, y0: float, x1: float, y1: float) -> None:
        """Report a rectangle drawn with the draw tool, in world coordinates.

        The canvas does not own the layout, so it only says where the box is; the window decides which layer it lands
        on and rebuilds the target."""
        self.rectangleDrawn.emit(x0, y0, x1, y1)

    def nudge(self, dx_px: float, dy_px: float, nm: float) -> None:
        """Move the selected fragment by `nm` in the world direction that corresponds to a screen direction."""
        if self.selected is None:
            return
        eng = self.require_engine()
        if eng.fixed_mask is not None:
            return
        v = self.view
        a = v.to_world((0.0, 0.0))
        b = v.to_world((dx_px, dy_px))
        d = b - a
        n = eng.fl.normals()[self.selected]
        step = float(np.dot(d / max(np.hypot(*d), 1e-12), n)) * nm
        value = float(np.clip(eng.deltas[self.selected] + step, -MAX_BIAS, MAX_BIAS))
        eng.set_delta(self.selected, value)
        self.request_render()
        self.correctionCommitted.emit("nudge")

    def keyPressEvent(self, ev: QKeyEvent) -> None:
        step = 5.0 if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1.0
        key = ev.key()
        if key == Qt.Key.Key_Left:
            self.nudge(-1.0, 0.0, step)
        elif key == Qt.Key.Key_Right:
            self.nudge(1.0, 0.0, step)
        elif key == Qt.Key.Key_Up:
            self.nudge(0.0, -1.0, step)
        elif key == Qt.Key.Key_Down:
            self.nudge(0.0, 1.0, step)
        elif key == Qt.Key.Key_Escape:
            self._draw_start = self._draw_now = None
            self.selected = None
            self.selectionChanged.emit(None)
            self.update()
        else:
            super().keyPressEvent(ev)

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        if self._auto_fit:
            self.fit()
