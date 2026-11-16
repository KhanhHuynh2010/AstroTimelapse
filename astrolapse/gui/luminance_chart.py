"""Small dependency-free, clickable luminance graph drawn by Qt."""
import math

from PySide6.QtCore import Qt, QRectF, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from . import theme


class LuminanceChart(QWidget):
    frame_selected = Signal(int)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(180)
        self.analysis = None
        self.corrected = None
        self.current = 0
        # The curves change rarely but the cursor moves every playback frame,
        # so the static plot is rendered once into a pixmap.
        self._plot = None

    def set_analysis(self, analysis):
        self.analysis = analysis
        self._plot = None
        self.update()

    def set_current(self, index):
        self.current = index
        self.update()

    def set_corrected(self, values):
        self.corrected = values
        self._plot = None
        self.update()

    def resizeEvent(self, event):
        self._plot = None
        super().resizeEvent(event)

    def plot_rect(self):
        return QRectF(56, 34, max(1, self.width() - 72), max(1, self.height() - 60))

    def mousePressEvent(self, event):
        rect = self.plot_rect()
        if event.button() == Qt.MouseButton.LeftButton and self.analysis and rect.contains(event.position()):
            count = len(self.analysis.frames)
            index = round((event.position().x() - rect.left()) / rect.width() * (count - 1))
            self.frame_selected.emit(index)

    def paintEvent(self, event):
        ratio = self.devicePixelRatioF()
        if self._plot is None or self._plot.devicePixelRatio() != ratio:
            self._plot = QPixmap(self.size() * ratio)
            self._plot.setDevicePixelRatio(ratio)
            self._plot.fill(Qt.GlobalColor.transparent)
            painter = QPainter(self._plot)
            self._has_curves = self._paint_plot(painter)
            painter.end()
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._plot)
        if self._has_curves:
            rect = self.plot_rect()
            count = len(self.analysis.frames)
            x = int(rect.left() + self.current / max(count - 1, 1) * rect.width())
            painter.setPen(QPen(QColor(theme.TEXT), 1, Qt.PenStyle.DashLine))
            painter.drawLine(x, int(rect.top()), x, int(rect.bottom()))

    def _paint_plot(self, painter):
        """Draw everything except the cursor; True when curves were drawn."""
        painter.setFont(self.font())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.plot_rect()
        metrics = painter.fontMetrics()
        painter.setPen(QColor(theme.MUTED))
        painter.drawText(12, 20, "Luminance (EV)")
        # Legend: a colour swatch per curve, right-aligned above the plot.
        x = rect.right()
        for name, colour in reversed(list(zip(("Measured", "Target", "Corrected (before clipping)"),
                                              theme.SERIES))):
            x -= metrics.horizontalAdvance(name)
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(int(x), 20, name)
            x -= 16
            painter.setPen(QPen(QColor(colour), 2.5))
            painter.drawLine(int(x), 16, int(x) + 11, 16)
            x -= 14
        painter.setPen(QColor(theme.MUTED))
        if not self.analysis:
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "Analyze the sequence to display brightness")
            return False
        curves = [[frame.brightness for frame in self.analysis.frames], self.analysis.target]
        if self.corrected is not None and len(self.corrected) == len(self.analysis.frames):
            curves.append(self.corrected)
        values = [math.log2(max(v, 1e-10)) for curve in curves for v in curve if v is not None]
        if not values:
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "No readable frames; inspect analysis warnings")
            return False
        low, high = min(values), max(values)
        margin = max(0.1, (high - low) * 0.08)
        low, high = low - margin, high + margin
        count = len(self.analysis.frames)

        def point(index, value):
            return (rect.left() + index / max(count - 1, 1) * rect.width(),
                    rect.bottom() - (math.log2(max(value, 1e-10)) - low) / (high - low) * rect.height())

        for step in range(4):
            y = rect.top() + step / 3 * rect.height()
            painter.setPen(QPen(QColor(theme.GRID), 1))
            painter.drawLine(int(rect.left()), int(y), int(rect.right()), int(y))
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(QRectF(0, y - 9, rect.left() - 8, 18),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                             f"{high - step / 3 * (high - low):.1f}")
        for curve, color in zip(curves, theme.SERIES):
            path = QPainterPath()
            connected = False
            painter.setPen(QPen(QColor(color), 1.8))
            for index, value in enumerate(curve):
                if value is None:
                    connected = False
                    continue
                x, y = point(index, value)
                if connected:
                    path.lineTo(x, y)
                else:
                    path.moveTo(x, y)
                # Points make isolated frames visible without bridging missing data.
                painter.drawEllipse(QRectF(x - 1.5, y - 1.5, 3, 3))
                connected = True
            painter.drawPath(path)
        painter.setPen(QColor(theme.MUTED))
        labels = QRectF(rect.left(), rect.bottom() + 4, rect.width(), 18)
        painter.drawText(labels, Qt.AlignmentFlag.AlignLeft, "Frame 1")
        painter.drawText(labels, Qt.AlignmentFlag.AlignRight, str(count))
        painter.drawText(labels, Qt.AlignmentFlag.AlignHCenter, "Click to jump to a frame")
        return True
