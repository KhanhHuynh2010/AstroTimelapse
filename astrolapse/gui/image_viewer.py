"""Frame viewer: fits the image by default; wheel zooms, drag pans.

Zoom is measured in screen pixels per *source* pixel, so 100% means one source
pixel per screen pixel even while a smaller preview is on screen. When the
user zooms in on a reduced preview the viewer asks for the full-resolution
frame through ``detail_needed``.

Crop: ``set_crop`` gives a normalized (left, top, width, height) region and its
shape. While editing, the region is drawn over the frame and can be moved
(drag inside) or resized from a corner with the shape kept; the result is
reported by ``crop_changed``. When not editing, the fitted view shows only the
cropped region, as the rendered video will.
"""
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QLabel

from astrolapse.core.crop_geometry import move_crop, resize_crop

MAX_ZOOM = 8.0
_STEP = 1.25
_HANDLE = 12  # Corner grab distance in screen pixels.


class ImageViewer(QLabel):
    detail_needed = Signal()
    zoom_changed = Signal()
    crop_changed = Signal(object)  # Normalized (left, top, width, height) after an edit.

    def __init__(self):
        super().__init__("Import an image folder to begin")
        self.setObjectName("viewer")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(320, 240)
        self.setToolTip("Mouse wheel: zoom   Drag: pan   Double-click: 100% / fit")
        self.image = QPixmap()
        self.source_width = 0
        self.zoom = None  # None fits the image; otherwise screen pixels per source pixel.
        self.center = QPointF(0.5, 0.5)  # Image point shown at the middle, normalized.
        self._fitted = None
        self._drag = None
        self.crop = None  # Normalized (left, top, width, height) or None.
        self.crop_ratio = 1.0  # Normalized width / height of the crop shape.
        self.crop_editing = False
        self._crop_drag = None

    # Crop --------------------------------------------------------------------
    def set_crop(self, rect, ratio_n=None, editing=None):
        """rect None removes the crop; ratio_n is the shape in normalized units."""
        self.crop = tuple(rect) if rect is not None else None
        if ratio_n is not None:
            self.crop_ratio = ratio_n
        if editing is not None:
            self.crop_editing = bool(editing) and self.crop is not None
        if self.crop is None:
            self.crop_editing = False
        self._crop_drag = None
        self.setMouseTracking(self.crop_editing)
        self._fitted = None
        self.update()

    def _crop_target(self):
        """Widget rectangle of the crop on the full-frame view."""
        target = self._target()
        left, top, width, height = self.crop
        return QRectF(target.left() + left * target.width(), target.top() + top * target.height(),
                      width * target.width(), height * target.height())

    def _normalized(self, point):
        target = self._target()
        return (min(max((point.x() - target.left()) / target.width(), 0.0), 1.0),
                min(max((point.y() - target.top()) / target.height(), 0.0), 1.0))

    def _crop_hit(self, point):
        """("corner", anchor) for a corner, ("move", None) inside, None elsewhere."""
        if self.crop is None or not self.crop_editing or self.image.isNull():
            return None
        box = self._crop_target()
        left, top, width, height = self.crop
        corners = ((box.topLeft(), (left + width, top + height)), (box.topRight(), (left, top + height)),
                   (box.bottomLeft(), (left + width, top)), (box.bottomRight(), (left, top)))
        for corner, anchor in corners:
            if abs(point.x() - corner.x()) <= _HANDLE and abs(point.y() - corner.y()) <= _HANDLE:
                return "corner", anchor
        return ("move", None) if box.contains(point) else None

    def showing_crop_only(self):
        """True when the fitted view shows just the cropped region."""
        return self.crop is not None and not self.crop_editing and self.zoom is None

    # Content -----------------------------------------------------------------
    def show_image(self, image, source_width=0):
        """source_width: width of the full-resolution frame this image stands for."""
        self.image = QPixmap.fromImage(image)
        self.source_width = max(int(source_width or 0), self.image.width())
        self._fitted = None
        if self.text():
            self.setText("")
        self.update()

    def message(self, text):
        self.image = QPixmap()
        self._fitted = None
        self.setText(text)
        self.update()

    def wants_detail(self):
        """True when zoomed in on an image smaller than its source frame."""
        return self.zoom is not None and not self.image.isNull() and self.image.width() < self.source_width

    # Geometry ----------------------------------------------------------------
    def _area(self):
        return QRectF(self.contentsRect()).adjusted(1, 1, -1, -1)

    def fit_zoom(self):
        """Zoom value at which the whole image fits the viewer."""
        if self.image.isNull():
            return 1.0
        area = self._area()
        fit = min(area.width() / self.image.width(), area.height() / self.image.height())
        return max(fit * self.image.width() / self.source_width, 1e-6)

    def _display_size(self):
        scale = (self.zoom or self.fit_zoom()) * self.source_width / self.image.width()
        return self.image.width() * scale, self.image.height() * scale

    def _clamp_center(self):
        area = self._area()
        width, height = self._display_size()
        x = 0.5 if width <= area.width() else min(max(self.center.x(), area.width() / 2 / width),
                                                  1 - area.width() / 2 / width)
        y = 0.5 if height <= area.height() else min(max(self.center.y(), area.height() / 2 / height),
                                                    1 - area.height() / 2 / height)
        self.center = QPointF(x, y)

    def _target(self):
        area = self._area()
        width, height = self._display_size()
        return QRectF(area.center().x() - self.center.x() * width,
                      area.center().y() - self.center.y() * height, width, height)

    # Zoom control ------------------------------------------------------------
    def set_zoom(self, zoom, anchor=None):
        """zoom None (or at/below the fit size) fits the image; anchor is the widget point kept in place."""
        if self.image.isNull():
            return
        fit = self.fit_zoom()
        if zoom is not None:
            zoom = min(float(zoom), max(MAX_ZOOM, fit))
        if zoom is None or zoom <= fit * 1.001:
            changed = self.zoom is not None
            self.zoom, self.center = None, QPointF(0.5, 0.5)
        else:
            area = self._area()
            anchor = anchor if anchor is not None else area.center()
            before = self._target()
            point = QPointF((anchor.x() - before.left()) / before.width(),
                            (anchor.y() - before.top()) / before.height())
            changed = zoom != self.zoom
            self.zoom = zoom
            width, height = self._display_size()
            self.center = QPointF(point.x() - (anchor.x() - area.center().x()) / width,
                                  point.y() - (anchor.y() - area.center().y()) / height)
            self._clamp_center()
        self.update()
        if changed:
            self.zoom_changed.emit()
            if self.wants_detail():
                self.detail_needed.emit()

    def toggle_actual_size(self, anchor=None):
        self.set_zoom(1.0 if self.zoom is None else None, anchor)

    def zoom_text(self):
        return "Fit" if self.zoom is None else f"{self.zoom * 100:.0f}%"

    # Events ------------------------------------------------------------------
    def wheelEvent(self, event):
        if self.image.isNull() or not event.angleDelta().y():
            return super().wheelEvent(event)
        current = self.zoom or self.fit_zoom()
        self.set_zoom(current * _STEP ** (event.angleDelta().y() / 120), event.position())
        event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self.image.isNull():
            self._drag = None
            self.toggle_actual_size(event.position())

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.image.isNull():
            return
        hit = self._crop_hit(event.position())
        if hit is not None:
            self._crop_drag = (hit[0], hit[1], self._normalized(event.position()), self.crop)
            return
        if self.zoom is not None:
            self._drag = (event.position(), QPointF(self.center))
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self._crop_drag is not None:
            kind, anchor, start, rect = self._crop_drag
            point = self._normalized(event.position())
            if kind == "move":
                self.crop = move_crop(rect, point[0] - start[0], point[1] - start[1])
            else:
                self.crop = resize_crop(anchor, point, self.crop_ratio)
            self.update()
            return
        if self._drag is None and self.crop_editing:
            hit = self._crop_hit(event.position())
            if hit is None:
                self.unsetCursor()
            elif hit[0] == "move":
                self.setCursor(Qt.CursorShape.SizeAllCursor)
            else:
                # The anchor is the opposite corner: same side on both axes means "\" diagonal.
                grabbed_left = hit[1][0] > self.crop[0]
                grabbed_top = hit[1][1] > self.crop[1]
                self.setCursor(Qt.CursorShape.SizeFDiagCursor if grabbed_left == grabbed_top
                               else Qt.CursorShape.SizeBDiagCursor)
        if self._drag is not None:
            start, center = self._drag
            width, height = self._display_size()
            delta = event.position() - start
            self.center = QPointF(center.x() - delta.x() / width, center.y() - delta.y() / height)
            self._clamp_center()
            self.update()

    def mouseReleaseEvent(self, event):
        if self._crop_drag is not None:
            start_rect = self._crop_drag[3]
            self._crop_drag = None
            if self.crop != start_rect:
                self.crop_changed.emit(self.crop)
            return
        if self._drag is not None:
            self._drag = None
            self.unsetCursor()

    def resizeEvent(self, event):
        self._fitted = None
        if not self.image.isNull() and self.zoom is not None:
            if self.zoom <= self.fit_zoom() * 1.001:
                self.set_zoom(None)
            else:
                self._clamp_center()
        super().resizeEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)  # Frame and background, or the message text.
        if self.image.isNull():
            return
        painter = QPainter(self)
        area = self._area()
        painter.setClipRect(area)
        if self.zoom is None:
            # A cached high-quality downscale; QPainter's own smoothing aliases
            # when reducing a large frame several times.
            size = area.size().toSize()
            crop_only = self.showing_crop_only()
            if self._fitted is None or self._fitted[0] != size:
                source = self.image
                if crop_only:
                    left, top, width, height = self.crop
                    source = self.image.copy(round(left * self.image.width()), round(top * self.image.height()),
                                             max(1, round(width * self.image.width())),
                                             max(1, round(height * self.image.height())))
                self._fitted = (size, source.scaled(size, Qt.AspectRatioMode.KeepAspectRatio,
                                                    Qt.TransformationMode.SmoothTransformation))
            fitted = self._fitted[1]
            painter.drawPixmap(QPointF(area.center().x() - fitted.width() / 2,
                                       area.center().y() - fitted.height() / 2), fitted)
            if crop_only:
                self._draw_label(painter, area, "Crop preview")
            else:
                self._draw_crop(painter, area)
            return
        self._clamp_center()
        target = self._target()
        # Above 2 screen pixels per image pixel, show the pixels themselves.
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,
                              target.width() / self.image.width() < 2)
        painter.drawPixmap(target, self.image, QRectF(self.image.rect()))
        self._draw_crop(painter, area)
        self._draw_label(painter, area, self.zoom_text() +
                         ("  ·  loading full resolution" if self.wants_detail() else ""))

    def _draw_crop(self, painter, area):
        """Dim everything outside the crop; while editing add a frame, thirds and corners."""
        if self.crop is None:
            return
        box = self._crop_target()
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 150 if self.crop_editing else 215))
        for part in (QRectF(area.left(), area.top(), area.width(), box.top() - area.top()),
                     QRectF(area.left(), box.bottom(), area.width(), area.bottom() - box.bottom()),
                     QRectF(area.left(), box.top(), box.left() - area.left(), box.height()),
                     QRectF(box.right(), box.top(), area.right() - box.right(), box.height())):
            if part.width() > 0 and part.height() > 0:
                painter.drawRect(part)
        if self.crop_editing:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(255, 255, 255, 90), 1))
            for step in (1, 2):
                x = box.left() + box.width() * step / 3
                y = box.top() + box.height() * step / 3
                painter.drawLine(QPointF(x, box.top()), QPointF(x, box.bottom()))
                painter.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))
            painter.setPen(QPen(QColor("#e6e9ee"), 1.5))
            painter.drawRect(box)
            painter.setPen(QPen(QColor("#ffffff"), 4))
            length = min(18.0, box.width() / 3, box.height() / 3)
            for corner, dx, dy in ((box.topLeft(), 1, 1), (box.topRight(), -1, 1),
                                   (box.bottomLeft(), 1, -1), (box.bottomRight(), -1, -1)):
                painter.drawLine(corner, QPointF(corner.x() + dx * length, corner.y()))
                painter.drawLine(corner, QPointF(corner.x(), corner.y() + dy * length))
        painter.restore()

    def _draw_label(self, painter, area, label):
        metrics = painter.fontMetrics()
        box = QRectF(0, 0, metrics.horizontalAdvance(label) + 16, metrics.height() + 8)
        box.moveBottomRight(QPointF(area.right() - 8, area.bottom() - 8))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 170))
        painter.drawRoundedRect(box, 5, 5)
        painter.setPen(QColor("#e6e9ee"))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, label)
