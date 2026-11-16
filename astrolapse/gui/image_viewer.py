"""Frame viewer: fits the image by default; wheel zooms, drag pans.

Zoom is measured in screen pixels per *source* pixel, so 100% means one source
pixel per screen pixel even while a smaller preview is on screen. When the
user zooms in on a reduced preview the viewer asks for the full-resolution
frame through ``detail_needed``.
"""
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QLabel

MAX_ZOOM = 8.0
_STEP = 1.25


class ImageViewer(QLabel):
    detail_needed = Signal()
    zoom_changed = Signal()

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
        if event.button() == Qt.MouseButton.LeftButton and self.zoom is not None and not self.image.isNull():
            self._drag = (event.position(), QPointF(self.center))
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self._drag is not None:
            start, center = self._drag
            width, height = self._display_size()
            delta = event.position() - start
            self.center = QPointF(center.x() - delta.x() / width, center.y() - delta.y() / height)
            self._clamp_center()
            self.update()

    def mouseReleaseEvent(self, event):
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
            if self._fitted is None or self._fitted[0] != size:
                self._fitted = (size, self.image.scaled(size, Qt.AspectRatioMode.KeepAspectRatio,
                                                        Qt.TransformationMode.SmoothTransformation))
            fitted = self._fitted[1]
            painter.drawPixmap(QPointF(area.center().x() - fitted.width() / 2,
                                       area.center().y() - fitted.height() / 2), fitted)
            return
        self._clamp_center()
        target = self._target()
        # Above 2 screen pixels per image pixel, show the pixels themselves.
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,
                              target.width() / self.image.width() < 2)
        painter.drawPixmap(target, self.image, QRectF(self.image.rect()))
        label = self.zoom_text() + ("  ·  loading full resolution" if self.wants_detail() else "")
        metrics = painter.fontMetrics()
        box = QRectF(0, 0, metrics.horizontalAdvance(label) + 16, metrics.height() + 8)
        box.moveBottomRight(QPointF(area.right() - 8, area.bottom() - 8))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 170))
        painter.drawRoundedRect(box, 5, 5)
        painter.setPen(QColor("#e6e9ee"))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, label)
