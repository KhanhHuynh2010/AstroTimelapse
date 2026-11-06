"""Small dependency-free, clickable luminance graph drawn by Qt."""
import math

from PySide6.QtCore import Qt, QRectF, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget


class LuminanceChart(QWidget):
    frame_selected = Signal(int)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(180)
        self.analysis = None
        self.corrected = None
        self.current = 0

    def set_analysis(self, analysis):
        self.analysis = analysis
        self.update()

    def set_current(self, index):
        self.current = index
        self.update()

    def set_corrected(self, values):
        self.corrected = values
        self.update()

    def plot_rect(self):
        return QRectF(65, 50, max(1, self.width() - 85), max(1, self.height() - 80))

    def mousePressEvent(self, event):
        rect = self.plot_rect()
        if event.button() == Qt.MouseButton.LeftButton and self.analysis and rect.contains(event.position()):
            count = len(self.analysis.frames)
            index = round((event.position().x() - rect.left()) / rect.width() * (count - 1))
            self.frame_selected.emit(index)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.plot_rect()
        painter.setPen(QColor("#c4cedb"))
        painter.drawText(10, 18, "Luminance (EV)   Blue: measured   Gold: target")
        painter.drawText(10, 36, "Green: corrected estimate before clipping   Click to navigate")
        if not self.analysis:
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "Analyze the sequence to display brightness")
            return
        curves = [[frame.brightness for frame in self.analysis.frames], self.analysis.target]
        if self.corrected is not None and len(self.corrected) == len(self.analysis.frames):
            curves.append(self.corrected)
        values = [math.log2(max(v, 1e-10)) for curve in curves for v in curve if v is not None]
        if not values:
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "No readable frames; inspect analysis warnings")
            return
        low, high = min(values), max(values)
        margin = max(0.1, (high - low) * 0.08)
        low, high = low - margin, high + margin
        count = len(self.analysis.frames)

        def point(index, value):
            return (rect.left() + index / max(count - 1, 1) * rect.width(),
                    rect.bottom() - (math.log2(max(value, 1e-10)) - low) / (high - low) * rect.height())

        painter.setPen(QPen(QColor("#465364"), 1))
        for step in range(4):
            y = rect.top() + step / 3 * rect.height()
            painter.drawLine(int(rect.left()), int(y), int(rect.right()), int(y))
            painter.drawText(5, int(y + 4), f"{high - step / 3 * (high - low):.1f}")
        for curve, color in zip(curves, ("#71b7ff", "#f0c76b", "#76d6a1")):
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
        x = point(self.current, 1)[0]
        painter.setPen(QPen(QColor("#eeeeee"), 1, Qt.PenStyle.DashLine))
        painter.drawLine(int(x), int(rect.top()), int(x), int(rect.bottom()))
        painter.drawText(int(rect.left()), self.height() - 6, "1")
        painter.drawText(int(rect.right()) - 35, self.height() - 6, str(count))
