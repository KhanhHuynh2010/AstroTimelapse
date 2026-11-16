"""Video settings and asynchronous FFmpeg encoder discovery."""
import logging
import os
from pathlib import Path
from threading import Event

from PySide6.QtCore import QThread, Signal, Qt
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QComboBox, QSpinBox, QDialogButtonBox,
    QFileDialog, QMessageBox, QWidget)

from astrolapse.core.sequence_manager import Cancelled
from astrolapse.export.video_encoder import (
    AUDIO_EXTENSIONS, MAX_FPS, MIN_FPS, VideoSettings, detect_capabilities,
)

log = logging.getLogger(__name__)


class EncoderDetectionWorker(QThread):
    result = Signal(object)
    error = Signal(str)

    def __init__(self, ffmpeg_path):
        super().__init__()
        self.ffmpeg_path = ffmpeg_path
        self.cancel = Event()

    def run(self):
        try:
            capabilities = detect_capabilities(self.ffmpeg_path, self.cancel)
            if not self.cancel.is_set():
                self.result.emit(capabilities)
        except Cancelled:
            pass
        except Exception as error:
            log.exception("Encoder detection failed")
            self.error.emit(str(error))


def unused_path(path):
    """Return path, or path with a -002, -003… suffix when it already exists."""
    path = Path(path)
    candidate, number = path, 2
    while os.path.lexists(candidate) and number < 10000:
        candidate = path.with_name(f"{path.stem}-{number:03d}{path.suffix}")
        number += 1
    return candidate


class VideoRenderDialog(QDialog):
    def __init__(self, folder, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Render timelapse video")
        self.resize(650, 540)
        self.initial = settings
        self.detection_worker = None
        layout = QVBoxLayout(self)
        note = QLabel("Render every analyzed frame into a new MP4. Existing files are never overwritten. "
                      "Auto tries NVIDIA, then AMD, then CPU.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.form_widget = QWidget()
        form = QFormLayout(self.form_widget)
        destination = QHBoxLayout()
        self.output = QLineEdit(str(unused_path(Path(folder).parent / "AstroLapse.mp4")))
        destination.addWidget(self.output)
        output_browse = QPushButton("Browse…")
        output_browse.clicked.connect(self.choose_output)
        destination.addWidget(output_browse)
        form.addRow("New MP4 file", destination)
        self.resolution = QComboBox()
        self.resolution.addItem("1080p — 1920 × 1080", "1080p")
        self.resolution.addItem("4K UHD — 3840 × 2160", "4k")
        self.resolution.setCurrentIndex(self.resolution.findData(settings.resolution))
        form.addRow("Resolution", self.resolution)
        self.fps = QSpinBox()
        self.fps.setRange(MIN_FPS, MAX_FPS)
        self.fps.setSuffix(" FPS")
        self.fps.setValue(settings.fps)
        self.fps.setToolTip("Common rates: 24, 25, 30, 60. Lower values make the timelapse slower.")
        form.addRow("Frame rate", self.fps)
        self.codec = QComboBox()
        self.codec.addItem("H.264", "h264")
        self.codec.addItem("H.265 / HEVC (if available)", "h265")
        self.codec.setCurrentIndex(self.codec.findData(settings.codec))
        form.addRow("Codec", self.codec)
        self.hardware = QComboBox()
        for title, value in (("Auto (GPU if it works, else CPU)", "auto"), ("NVIDIA NVENC", "nvenc"),
                             ("AMD AMF (Radeon)", "amf"), ("CPU", "cpu")):
            self.hardware.addItem(title, value)
        self.hardware.setCurrentIndex(self.hardware.findData(settings.hardware))
        form.addRow("Encoder", self.hardware)
        self.quality = QSpinBox()
        self.quality.setRange(0, 51)
        self.quality.setValue(settings.quality)
        form.addRow("Quality (lower = higher)", self.quality)
        self.fit = QComboBox()
        self.fit.addItem("Fit with black padding", "pad")
        self.fit.addItem("Fill and crop edges", "crop")
        self.fit.setCurrentIndex(self.fit.findData(settings.fit))
        form.addRow("Aspect ratio", self.fit)
        executable = QHBoxLayout()
        self.ffmpeg_path = QLineEdit(settings.ffmpeg_path)
        self.ffmpeg_path.setPlaceholderText("Blank: find ffmpeg on PATH")
        executable.addWidget(self.ffmpeg_path)
        ffmpeg_browse = QPushButton("Browse…")
        ffmpeg_browse.clicked.connect(self.choose_ffmpeg)
        executable.addWidget(ffmpeg_browse)
        form.addRow("FFmpeg executable", executable)
        music = QHBoxLayout()
        self.audio_path = QLineEdit(settings.audio_path)
        self.audio_path.setPlaceholderText("Blank: silent video")
        music.addWidget(self.audio_path)
        music_browse = QPushButton("Browse…")
        music_browse.clicked.connect(self.choose_music)
        music.addWidget(music_browse)
        music_clear = QPushButton("Clear")
        music_clear.clicked.connect(self.audio_path.clear)
        music.addWidget(music_clear)
        form.addRow("Music", music)
        layout.addWidget(self.form_widget)
        self.detect_button = QPushButton("Detect Encoders")
        self.detect_button.clicked.connect(self.detect_encoders)
        layout.addWidget(self.detect_button)
        self.capabilities = QLabel("Detection lists encoders advertised by FFmpeg; NVENC/AMF still require that GPU and its driver.")
        self.capabilities.setWordWrap(True)
        self.capabilities.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.capabilities)
        quality_note = QLabel("Quality uses CPU CRF, NVENC CQ or AMF QP; values are approximate across encoders. "
                              "Video output is 8-bit with 4:2:0 chroma subsampling. "
                              "Music is encoded as AAC and cut to the video length with the start and fades "
                              "set in the Music tab; shorter music ends in silence.")
        quality_note.setWordWrap(True)
        layout.addWidget(quality_note)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Start Render")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def choose_output(self):
        filename, _ = QFileDialog.getSaveFileName(self, "Choose a new MP4 path", self.output.text(),
                                                 "MP4 video (*.mp4)")
        if filename:
            self.output.setText(str(Path(filename).with_suffix(".mp4")))

    def choose_music(self):
        pattern = " ".join("*" + extension for extension in sorted(AUDIO_EXTENSIONS))
        filename, _ = QFileDialog.getOpenFileName(self, "Choose music", self.audio_path.text(),
                                                 f"Audio ({pattern})")
        if filename:
            self.audio_path.setText(filename)

    def choose_ffmpeg(self):
        filename, _ = QFileDialog.getOpenFileName(self, "Choose FFmpeg executable", self.ffmpeg_path.text(),
                                                 "Executable (*.exe);;All files (*)")
        if filename:
            self.ffmpeg_path.setText(filename)

    def detect_encoders(self):
        if self.detection_worker:
            self.detection_worker.cancel.set()
            self.capabilities.setText("Cancelling encoder detection…")
            return
        self.detection_worker = EncoderDetectionWorker(self.ffmpeg_path.text().strip())
        self.detection_worker.result.connect(self.detection_complete)
        self.detection_worker.error.connect(self.detection_error)
        self.detection_worker.finished.connect(self.detection_finished)
        self.form_widget.setEnabled(False)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        self.detect_button.setText("Cancel Detection")
        self.capabilities.setText("Detecting FFmpeg encoders…")
        self.detection_worker.start()

    def detection_complete(self, capabilities):
        supported = ("libx264", "libx265", "h264_nvenc", "hevc_nvenc", "h264_amf", "hevc_amf")
        advertised = set(capabilities.encoders)
        names = ", ".join(name for name in supported if name in advertised) or "None"
        self.capabilities.setText(f"{capabilities.ffmpeg_path}\nAvailable supported encoders (advertised): {names}\n"
                                  "An advertised GPU encoder does not guarantee that this machine has that GPU.")

    def detection_error(self, message):
        self.capabilities.setText(f"Detection failed: {message}")

    def detection_finished(self):
        worker = self.detection_worker
        self.detection_worker = None
        worker.deleteLater()
        if worker.cancel.is_set():
            self.capabilities.setText("Encoder detection cancelled")
        self.form_widget.setEnabled(True)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(True)
        self.detect_button.setText("Detect Encoders")

    def settings(self):
        audio_path = self.audio_path.text().strip()
        # Start/fades are edited in the Music tab; a different song starts at 0.
        same_song = audio_path == self.initial.audio_path
        return VideoSettings(resolution=self.resolution.currentData(), fps=self.fps.value(),
            codec=self.codec.currentData(), hardware=self.hardware.currentData(),
            quality=self.quality.value(), fit=self.fit.currentData(), ffmpeg_path=self.ffmpeg_path.text().strip(),
            audio_path=audio_path, audio_start=self.initial.audio_start if same_song else 0.0,
            audio_fade_in=self.initial.audio_fade_in, audio_fade_out=self.initial.audio_fade_out)

    def destination(self):
        return Path(self.output.text().strip())

    def accept(self):
        if self.detection_worker:
            return
        path = self.destination()
        if (not self.output.text().strip() or path.suffix.lower() != ".mp4" or
                os.path.lexists(path) or not path.parent.is_dir()):
            QMessageBox.warning(self, "Invalid destination", "Choose a new .mp4 file inside an existing folder.")
            return
        try:
            settings = self.settings()
        except ValueError as error:
            QMessageBox.warning(self, "Invalid video settings", str(error))
            return
        if settings.audio_path and not Path(settings.audio_path).is_file():
            QMessageBox.warning(self, "Music not found", "Choose an existing music file or clear it.")
            return
        super().accept()

    def reject(self):
        if self.detection_worker:
            self.detection_worker.cancel.set()
            self.capabilities.setText("Detection is stopping. Close again after it finishes.")
            return
        super().reject()

    def closeEvent(self, event):
        if self.detection_worker:
            self.reject()
            event.ignore()
        else:
            super().closeEvent(event)
