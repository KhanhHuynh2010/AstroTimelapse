"""Soundtrack editor: music waveform with a draggable region used by the video."""
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget


def format_seconds(seconds):
    return f"{int(seconds // 60)}:{seconds % 60:04.1f}"


def max_start(music_duration, video_duration):
    """Latest start that still fills the video; short music may still skip its intro."""
    if music_duration <= 0:
        return 0.0
    if music_duration > video_duration:
        return music_duration - video_duration
    return max(0.0, music_duration - 1.0)


class SoundtrackWidget(QWidget):
    """X axis is music time. The highlighted region [start, start + video length]
    is the part of the song heard in the video; drag it to trim the intro."""
    start_changed = Signal(float)

    MARGIN = 8

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(110)
        self.setMouseTracking(True)
        self.waveform = None
        self.message = "Import music to show its waveform"
        self.start = 0.0
        self.video_duration = 0.0
        self.fade_in = 0.0
        self.fade_out = 0.0
        self.playhead = None
        self._drag_offset = None

    # State -----------------------------------------------------------------
    def set_waveform(self, waveform, message=""):
        self.waveform, self.message = waveform, message
        self.update()

    def set_region(self, start, video_duration, fade_in, fade_out):
        self.start, self.video_duration = start, video_duration
        self.fade_in, self.fade_out = fade_in, fade_out
        self.update()

    def set_playhead(self, seconds):
        self.playhead = seconds
        self.update()

    @property
    def duration(self):
        return self.waveform.duration if self.waveform else 0.0

    # Geometry --------------------------------------------------------------
    def _track(self):
        return QRectF(self.MARGIN, 18, max(1, self.width() - 2 * self.MARGIN), max(1, self.height() - 30))

    def _x(self, seconds):
        track = self._track()
        return track.left() + seconds / self.duration * track.width() if self.duration else track.left()

    def _seconds(self, x):
        track = self._track()
        return (x - track.left()) / track.width() * self.duration if self.duration else 0.0

    def _clamp(self, start):
        return min(max(0.0, start), max_start(self.duration, self.video_duration))

    # Interaction -----------------------------------------------------------
    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self.duration or not self.isEnabled():
            return
        clicked = self._seconds(event.position().x())
        if not self.start <= clicked <= self.start + self.video_duration:
            # Clicking outside the region starts it there.
            self._move_to(clicked)
        self._drag_offset = clicked - self.start

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None:
            self._move_to(self._seconds(event.position().x()) - self._drag_offset)
        elif self.duration:
            inside = self.start <= self._seconds(event.position().x()) <= self.start + self.video_duration
            self.setCursor(Qt.CursorShape.OpenHandCursor if inside else Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event):
        self._drag_offset = None

    def _move_to(self, start):
        start = round(self._clamp(start), 2)
        if start != self.start:
            self.start = start
            self.update()
            self.start_changed.emit(start)

    # Painting ----------------------------------------------------------------
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = self._track()
        painter.fillRect(track, QColor("#171a1f"))
        if not self.waveform or not self.duration:
            painter.setPen(QColor("#9aa6b5"))
            painter.drawText(track, Qt.AlignmentFlag.AlignCenter, self.message)
            return
        end = self.start + self.video_duration
        region = QRectF(self._x(self.start), track.top(), self._x(min(end, self.duration)) - self._x(self.start),
                        track.height())
        painter.fillRect(region, QColor(54, 92, 135, 150))
        middle, half = track.center().y(), track.height() / 2 - 2
        columns = max(1, int(track.width()))
        for column in range(columns):
            seconds = (column + 0.5) / columns * self.duration
            height = self.waveform.peak_at(seconds) * half
            used = self.start <= seconds <= end
            painter.setPen(QColor("#9fd0ff" if used else "#55606e"))
            x = track.left() + column
            painter.drawLine(QPointF(x, middle - height), QPointF(x, middle + height))
        # Fade ramps as volume envelopes over the region.
        painter.setPen(QPen(QColor("#f0c76b"), 1.6))
        envelope = QPainterPath()
        top, bottom = track.top() + 2, track.bottom() - 2
        points = [(self.start, bottom if self.fade_in > 0 else top)]
        if self.fade_in > 0:
            points.append((self.start + min(self.fade_in, self.video_duration), top))
        if self.fade_out > 0:
            points.append((max(self.start, end - min(self.fade_out, self.video_duration)), top))
            points.append((end, bottom))
        else:
            points.append((end, top))
        polygon = QPolygonF([QPointF(self._x(min(s, self.duration)), y) for s, y in points])
        envelope.addPolygon(polygon)
        painter.drawPath(envelope)
        painter.setPen(QPen(QColor("#e6e9ee"), 1))
        painter.drawRect(region)
        if self.playhead is not None and 0 <= self.playhead <= self.duration:
            painter.setPen(QPen(QColor("#ff5a5a"), 1.5))
            x = self._x(self.playhead)
            painter.drawLine(QPointF(x, track.top()), QPointF(x, track.bottom()))
        painter.setPen(QColor("#c4cedb"))
        painter.drawText(QRectF(track.left(), 0, track.width(), 16), Qt.AlignmentFlag.AlignLeft,
                         f"Start {format_seconds(self.start)}  →  end {format_seconds(end)}")
        painter.drawText(QRectF(track.left(), 0, track.width(), 16), Qt.AlignmentFlag.AlignRight,
                         f"Song length {format_seconds(self.duration)}")
        if end > self.duration:
            painter.setPen(QColor("#f0c76b"))
            painter.drawText(QRectF(track.left(), track.bottom(), track.width(), 12),
                             Qt.AlignmentFlag.AlignRight,
                             f"Music ends {format_seconds(end - self.duration)} before the video; silence after")
