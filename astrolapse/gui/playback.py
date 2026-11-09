"""Real-time sequence playback from cached previews, with optional music.

Frames are decoded ahead on a background thread into a small bounded queue so
the GUI thread only displays them. Playback is a preview: corrected mode maps
the 8-bit cached preview through the same exposure formula used for export
(via a lookup table); RAW previews are the camera-embedded renderings.
"""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import logging
import os
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Thread
import time

import numpy as np
from PIL import Image
from PySide6.QtCore import QObject, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QImage

from astrolapse.core.deflicker_engine import exposure_lut_8bit
from astrolapse.export.music import fade_gain

log = logging.getLogger(__name__)
_QUEUE_FRAMES = 12
# Pillow releases the GIL while decoding/resizing, so a few workers scale.
_DECODE_WORKERS = max(2, min(4, (os.cpu_count() or 2) // 2))


def _load_frame(path, size, lut):
    with Image.open(path) as source:
        source.draft("RGB", size)
        image = source.convert("RGB")
    image.thumbnail(size, Image.Resampling.BILINEAR, reducing_gap=2.0)
    pixels = np.asarray(image)
    if lut is not None:
        pixels = lut[pixels]
    pixels = np.ascontiguousarray(pixels)
    height, width = pixels.shape[:2]
    return QImage(pixels.data, width, height, width * 3, QImage.Format.Format_RGB888).copy()


class FrameLoader(Thread):
    """Load (index, QImage | None) pairs in order; None marks an unavailable frame."""

    def __init__(self, preview_path, count, start, size, corrections=None):
        super().__init__(name="AstroLapse playback loader", daemon=True)
        self.preview_path, self.count, self.start_index = preview_path, count, start
        self.size, self.corrections = size, corrections
        self.frames = Queue(maxsize=_QUEUE_FRAMES)
        self.stop_event = Event()
        self.luts = {}

    def _lut(self, index):
        if self.corrections is None:
            return None
        ev = self.corrections[index]
        if ev is None or ev == 0:
            return None
        key = round(ev, 4)  # Sub-0.0001 EV differences are invisible in 8-bit.
        if key not in self.luts:
            self.luts[key] = exposure_lut_8bit(float(ev))
        return self.luts[key]

    def _load(self, index, lut):
        if self.stop_event.is_set():
            return None
        try:
            path = self.preview_path(index)
            return None if path is None else _load_frame(path, self.size, lut)
        except Exception:
            log.warning("Playback could not load frame %d", index + 1, exc_info=True)
            return None

    def run(self):
        # Decode in parallel but publish strictly in frame order.
        pending = deque()
        upcoming = iter(range(self.start_index, self.count))
        with ThreadPoolExecutor(_DECODE_WORKERS, thread_name_prefix="AstroLapse playback") as pool:
            while not self.stop_event.is_set():
                while len(pending) < _DECODE_WORKERS * 2:
                    index = next(upcoming, None)
                    if index is None:
                        break
                    pending.append((index, pool.submit(self._load, index, self._lut(index))))
                if not pending:
                    return
                index, future = pending.popleft()
                self._publish(index, future.result())

    def _publish(self, index, image):
        while not self.stop_event.is_set():
            try:
                self.frames.put((index, image), timeout=0.05)
                return
            except Full:
                continue

    def stop(self):
        self.stop_event.set()
        self.join(timeout=5)


class MusicPlayer:
    """Thin optional wrapper; playback works silently if QtMultimedia is unavailable."""

    def __init__(self, on_error=None):
        self.player = None
        self.on_error = on_error
        self.pending_position = None
        self.last_error = ""
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
            self.player = QMediaPlayer()
            self.output = QAudioOutput()
            self.player.setAudioOutput(self.output)
            self._ready = (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia,
                           QMediaPlayer.MediaStatus.BufferingMedia)
            self.player.mediaStatusChanged.connect(self._status_changed)
            self.player.errorOccurred.connect(self._error)
        except Exception:
            log.warning("Music preview is unavailable", exc_info=True)
            self.player = None
            self._report("Music preview is unavailable (QtMultimedia could not start)")
        self.source = ""

    @property
    def available(self):
        return self.player is not None

    def _report(self, message):
        self.last_error = message
        if self.on_error:
            self.on_error(message)

    def _error(self, error, text):
        log.warning("Music preview error %s: %s (%s)", error, text, self.source)
        self._report(f"Music preview failed: {text or error}")

    def _status_changed(self, status):
        # A seek requested before the file finished loading is applied here;
        # QMediaPlayer ignores setPosition on media that is still loading.
        if self.pending_position is not None and status in self._ready:
            self.player.setPosition(self.pending_position)
            self.pending_position = None

    def play(self, path, seconds):
        if not self.player or not path:
            return
        position = int(seconds * 1000)
        if path != self.source:
            self.player.setSource(QUrl.fromLocalFile(path))
            self.source = path
        if self.player.mediaStatus() in self._ready:
            self.player.setPosition(position)
            self.pending_position = None
        else:
            self.pending_position = position
        self.player.play()
        log.info("Music preview: %s from %.2f s", Path(path).name, seconds)

    def set_volume(self, gain):
        if self.player:
            self.output.setVolume(gain)

    def stop(self):
        if self.player:
            self.player.stop()


class Playback(QObject):
    """Drive frame display from wall-clock time so video stays in sync with music."""
    frame_ready = Signal(int, object)
    music_error = Signal(str)
    finished = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self.loader = None
        self.music = None
        self.last_index = 0
        self.dropped = 0
        self.pending = None

    @property
    def playing(self):
        return self.loader is not None

    def start(self, preview_path, count, start, fps, size, corrections=None, audio_path="",
              audio_start=0.0, fade_in=0.0, fade_out=0.0):
        """Music plays from audio_start + video time, with the render's fade envelope."""
        self.stop(emit=False)
        self.fps, self.count, self.start_index = fps, count, start
        self.last_index, self.dropped, self.pending = start, 0, None
        self.audio_start, self.fade_in, self.fade_out = audio_start, fade_in, fade_out
        self.loader = FrameLoader(preview_path, count, start, size, corrections)
        self.loader.start()
        self.audio = bool(audio_path)
        if audio_path:
            if self.music is None:
                self.music = MusicPlayer(on_error=self.music_error.emit)
            self._apply_volume(start / fps)
            self.music.play(audio_path, audio_start + start / fps)
        self.started = time.monotonic()
        self.timer.start(max(1, int(1000 / fps / 2)))

    def change_fps(self, fps):
        """Re-time playback from the frame on screen; music jumps to the same video time."""
        if self.loader is None or fps == self.fps:
            return
        self.fps = fps
        self.start_index = self.last_index
        self.started = time.monotonic()
        self.timer.start(max(1, int(1000 / fps / 2)))
        if self.audio and self.music and self.music.source:
            self.music.play(self.music.source, self.audio_start + self.last_index / fps)

    def _apply_volume(self, seconds):
        if self.audio and self.music:
            self.music.set_volume(fade_gain(seconds, self.count / self.fps, self.fade_in, self.fade_out))

    def _tick(self):
        if self.loader is None:
            return
        expected = self.start_index + int((time.monotonic() - self.started) * self.fps)
        due = None
        # Show the newest frame whose time has come; hold early frames back and
        # drop late ones so the picture keeps pace with the clock and music.
        while True:
            if self.pending is None:
                try:
                    self.pending = self.loader.frames.get_nowait()
                except Empty:
                    break
            if self.pending[0] > expected:
                break
            if due is not None:
                self.dropped += 1
            due, self.pending = self.pending, None
        if due is not None:
            self.last_index = due[0]
            self.frame_ready.emit(*due)
        self._apply_volume((time.monotonic() - self.started) + self.start_index / self.fps)
        # Hold the last frame for its full duration; a slow disk only adds lag.
        if self.last_index >= self.count - 1 and expected >= self.count:
            self.stop()

    def stop(self, emit=True):
        if self.loader is None:
            return
        self.timer.stop()
        loader, self.loader = self.loader, None
        loader.stop()
        if self.music:
            self.music.stop()
        if emit:
            self.finished.emit(self.last_index)
