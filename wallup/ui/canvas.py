"""Preview canvas: zoom/pan, drag to reframe, and a before/after split slider."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
from PySide6.QtWidgets import QWidget


def to_qimage(arr: np.ndarray) -> QImage:
    arr = np.ascontiguousarray(arr)
    h, w = arr.shape[:2]
    return QImage(arr.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()


class Canvas(QWidget):
    """Coordinates are in output pixels (e.g. 3840x2160); draft renders are just drawn smaller."""

    reframed = Signal(float, float)   # drag delta in output pixels
    dragFinished = Signal()

    HANDLE = 10      # px grab distance for crop edges/corners
    MIN_CROP = 0.03  # smallest crop side, normalised

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumSize(480, 300)
        self.setAcceptDrops(False)  # the main window handles drops
        self.after: QImage | None = None
        self.before: QImage | None = None
        self.out_w, self.out_h = 3840, 2160
        self.compare = False
        self.split = 0.5
        self.can_reframe = True
        self.message = "Drop an image, paste one (⌘V / Ctrl+V), or paste a Pinterest link"
        self.busy = ""
        self._scale, self._off, self._fit = 1.0, QPointF(), True
        self._drag = None  # ("split"|"reframe"|"pan", last_pos) or ("crop", edges, start_pos, start_box)
        # Crop mode: normalised [x0, y0, x1, y1] over the shown image; None = off.
        self.crop: list[float] | None = None
        self.crop_aspect: float | None = None  # locked width/height in pixels, None = free

    @property
    def dragging(self) -> bool:
        return bool(self._drag) and self._drag[0] == "reframe"

    # ---------------------------------------------------------------- API
    def set_images(self, after: QImage | None, before: QImage | None, out_w: int, out_h: int):
        size_changed = (out_w, out_h) != (self.out_w, self.out_h)
        self.after, self.before, self.out_w, self.out_h = after, before, out_w, out_h
        if size_changed or self._fit:
            self.fit_view()
        self.update()

    def fit_view(self):
        self._fit = True
        m = 24
        s = min((self.width() - 2 * m) / self.out_w, (self.height() - 2 * m) / self.out_h)
        self._scale = max(s, 0.01)
        self._off = QPointF((self.width() - self.out_w * s) / 2, (self.height() - self.out_h * s) / 2)
        self.update()

    def actual_size(self):
        """1 output pixel = 1 physical screen pixel, centred."""
        self._fit = False
        c = QPointF(self.width() / 2, self.height() / 2)
        self._zoom_at(c, (1 / self.devicePixelRatioF()) / self._scale)

    # ---------------------------------------------------------------- paint
    def _rect(self) -> QRectF:
        return QRectF(self._off.x(), self._off.y(), self.out_w * self._scale, self.out_h * self._scale)

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(24, 24, 27))
        r = self._rect()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, self._scale < 1.5)
        if self.after is None:
            p.setPen(QColor(160, 160, 170))
            p.setFont(QFont(self.font().family(), 13))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.message)
            return
        p.drawImage(r, self.after)
        if self.compare and self.before is not None:
            sx = r.left() + r.width() * self.split
            p.save()
            p.setClipRect(QRectF(r.left(), r.top(), sx - r.left(), r.height()))
            p.drawImage(r, self.before)
            p.restore()
            p.setPen(QPen(QColor(255, 255, 255, 220), 2))
            p.drawLine(QPointF(sx, r.top()), QPointF(sx, r.bottom()))
            p.setBrush(QColor(255, 255, 255))
            p.drawEllipse(QPointF(sx, self.height() / 2), 9, 9)
            self._label(p, "Before", QPointF(max(r.left(), 0) + 12, max(r.top(), 0) + 12))
            self._label(p, "After", QPointF(min(r.right(), self.width()) - 70, max(r.top(), 0) + 12))
        if self.crop is not None:
            self._paint_crop(p, r)
        if self.busy:
            self._label(p, self.busy, QPointF(12, self.height() - 36))

    def _paint_crop(self, p: QPainter, r: QRectF):
        c = self._crop_px()
        shade = QColor(0, 0, 0, 150)
        for rect in (QRectF(r.left(), r.top(), r.width(), c.top() - r.top()),
                     QRectF(r.left(), c.bottom(), r.width(), r.bottom() - c.bottom()),
                     QRectF(r.left(), c.top(), c.left() - r.left(), c.height()),
                     QRectF(c.right(), c.top(), r.right() - c.right(), c.height())):
            p.fillRect(rect, shade)
        p.setPen(QPen(QColor(255, 255, 255, 90), 1))  # rule-of-thirds guides
        for i in (1, 2):
            x, y = c.left() + c.width() * i / 3, c.top() + c.height() * i / 3
            p.drawLine(QPointF(x, c.top()), QPointF(x, c.bottom()))
            p.drawLine(QPointF(c.left(), y), QPointF(c.right(), y))
        p.setPen(QPen(QColor(255, 255, 255), 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(c)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255))
        for pt in (c.topLeft(), c.topRight(), c.bottomLeft(), c.bottomRight()):
            p.drawRect(QRectF(pt.x() - 4, pt.y() - 4, 8, 8))
        sw, sh = (self.crop[2] - self.crop[0]) * self.out_w, (self.crop[3] - self.crop[1]) * self.out_h
        self._label(p, f"{sw:.0f} × {sh:.0f}", QPointF(c.left() + 8, c.top() + 8))

    # ---------------------------------------------------------------- crop
    def _crop_px(self) -> QRectF:
        r, (x0, y0, x1, y1) = self._rect(), self.crop
        return QRectF(r.left() + x0 * r.width(), r.top() + y0 * r.height(),
                      (x1 - x0) * r.width(), (y1 - y0) * r.height())

    def _crop_hit(self, pos: QPointF) -> str | None:
        """Which part of the crop box is under the mouse: corner/edge letters ("tl", "r"...), "move" or None."""
        c, t = self._crop_px(), self.HANDLE
        in_x, in_y = c.left() - t < pos.x() < c.right() + t, c.top() - t < pos.y() < c.bottom() + t
        e = ""
        if in_x and in_y:
            e += "t" if abs(pos.y() - c.top()) < t else "b" if abs(pos.y() - c.bottom()) < t else ""
            e += "l" if abs(pos.x() - c.left()) < t else "r" if abs(pos.x() - c.right()) < t else ""
        if len(e) == 1 and self.crop_aspect:
            e = ""  # a locked ratio can only be kept from a corner
        return e or ("move" if c.contains(pos) else None)

    def set_crop_aspect(self, ar: float | None):
        """Lock the ratio; reshape to the biggest box of that ratio around the current centre."""
        self.crop_aspect = ar
        if ar is None or self.crop is None:
            self.update()
            return
        n = ar * self.out_h / self.out_w  # ratio in normalised units
        w, h = (1.0, 1.0 / n) if n >= 1 else (n, 1.0)
        if h > 1:
            w, h = w / h, 1.0
        cx = min(max((self.crop[0] + self.crop[2]) / 2, w / 2), 1 - w / 2)
        cy = min(max((self.crop[1] + self.crop[3]) / 2, h / 2), 1 - h / 2)
        self.crop = [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2]
        self.update()

    def _drag_crop(self, edges: str, start: QPointF, box: list[float], pos: QPointF):
        r, m = self._rect(), self.MIN_CROP
        dx, dy = (pos.x() - start.x()) / r.width(), (pos.y() - start.y()) / r.height()
        x0, y0, x1, y1 = box
        if edges == "move":
            w, h = x1 - x0, y1 - y0
            x0, y0 = min(max(x0 + dx, 0), 1 - w), min(max(y0 + dy, 0), 1 - h)
            x1, y1 = x0 + w, y0 + h
        else:
            if "l" in edges:
                x0 = min(max(x0 + dx, 0), x1 - m)
            if "r" in edges:
                x1 = max(min(x1 + dx, 1), x0 + m)
            if "t" in edges:
                y0 = min(max(y0 + dy, 0), y1 - m)
            if "b" in edges:
                y1 = max(min(y1 + dy, 1), y0 + m)
            if self.crop_aspect:  # corner: width leads, height follows, opposite corner stays put
                n = self.crop_aspect * self.out_h / self.out_w
                h, room = (x1 - x0) / n, (y1 if "t" in edges else 1 - y0)
                if h > room:  # would leave the image: shrink width instead
                    h = room
                    if "l" in edges:
                        x0 = x1 - h * n
                    else:
                        x1 = x0 + h * n
                if "t" in edges:
                    y0 = y1 - h
                else:
                    y1 = y0 + h
        self.crop = [x0, y0, x1, y1]
        self.update()

    def _label(self, p: QPainter, text: str, at: QPointF):
        fm = p.fontMetrics()
        box = QRectF(at, fm.size(0, text)).adjusted(-8, -4, 8, 4)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 160))
        p.drawRoundedRect(box, 6, 6)
        p.setPen(QColor(240, 240, 240))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    # ---------------------------------------------------------------- input
    def resizeEvent(self, _):
        if self._fit:
            self.fit_view()

    def wheelEvent(self, e):
        if self.after is None:
            return
        self._fit = False
        self._zoom_at(e.position(), 1.0015 ** e.angleDelta().y())

    def _zoom_at(self, pos: QPointF, factor: float):
        new = min(max(self._scale * factor, 0.02), 8.0)
        f = new / self._scale
        self._off = pos - (pos - self._off) * f
        self._scale = new
        self.update()

    def mouseDoubleClickEvent(self, _):
        self.fit_view()

    def _near_split(self, pos: QPointF) -> bool:
        r = self._rect()
        return self.compare and abs(pos.x() - (r.left() + r.width() * self.split)) < 10

    def mousePressEvent(self, e):
        pos = e.position()
        pan = e.button() == Qt.MouseButton.MiddleButton or e.modifiers() & Qt.KeyboardModifier.AltModifier
        hit = self._crop_hit(pos) if self.crop is not None and not pan else None
        if hit and e.button() == Qt.MouseButton.LeftButton:
            self._drag = ("crop", hit, pos, list(self.crop))
        elif self.crop is not None and not pan:
            return  # outside the crop box: nothing to reframe while cropping
        elif e.button() == Qt.MouseButton.LeftButton and self._near_split(pos):
            self._drag = ("split", pos)
        elif pan or (e.button() == Qt.MouseButton.LeftButton and not self.can_reframe):
            self._drag = ("pan", pos)
        elif e.button() == Qt.MouseButton.LeftButton:
            self._drag = ("reframe", pos)

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self._drag and self._drag[0] == "crop":
            self._drag_crop(self._drag[1], self._drag[2], self._drag[3], pos)
            return
        if not self._drag and self.crop is not None:
            hit = self._crop_hit(pos)
            self.setCursor({"tl": Qt.CursorShape.SizeFDiagCursor, "br": Qt.CursorShape.SizeFDiagCursor,
                            "tr": Qt.CursorShape.SizeBDiagCursor, "bl": Qt.CursorShape.SizeBDiagCursor,
                            "l": Qt.CursorShape.SizeHorCursor, "r": Qt.CursorShape.SizeHorCursor,
                            "t": Qt.CursorShape.SizeVerCursor, "b": Qt.CursorShape.SizeVerCursor,
                            "move": Qt.CursorShape.SizeAllCursor}.get(hit, Qt.CursorShape.ArrowCursor))
            return
        if not self._drag:
            cur = Qt.CursorShape.SplitHCursor if self._near_split(pos) else (
                Qt.CursorShape.OpenHandCursor if self.after is not None else Qt.CursorShape.ArrowCursor)
            self.setCursor(cur)
            return
        kind, last = self._drag
        d = pos - last
        self._drag = (kind, pos)
        if kind == "split":
            r = self._rect()
            self.split = min(max((pos.x() - r.left()) / r.width(), 0.0), 1.0)
            self.update()
        elif kind == "pan":
            self._fit = False
            self._off += d
            self.update()
        else:
            self.reframed.emit(d.x() / self._scale, d.y() / self._scale)

    def mouseReleaseEvent(self, _):
        if self._drag and self._drag[0] == "reframe":
            self.dragFinished.emit()
        self._drag = None
