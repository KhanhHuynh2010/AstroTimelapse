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
from astrolapse.export.video_encoder import VideoSettings, detect_capabilities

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


class VideoRenderDialog(QDialog):
    def __init__(self, folder, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Render timelapse video")
        self.resize(650, 540)
        self.detection_worker = None
        layout = QVBoxLayout(self)
        note = QLabel("Render every analyzed frame into a new MP4. Existing files are never overwritten. "
                      "Auto can retry on CPU if NVIDIA encoding fails.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.form_widget = QWidget()
        form = QFormLayout(self.form_widget)
        destination = QHBoxLayout()
        self.output = QLineEdit(str(Path(folder).parent / "AstroLapse.mp4"))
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
        self.fps = QComboBox()
        for value in (24, 25, 30, 60):
            self.fps.addItem(f"{value} FPS", value)
        self.fps.setCurrentIndex(self.fps.findData(settings.fps))
        form.addRow("Frame rate", self.fps)
        self.codec = QComboBox()
        self.codec.addItem("H.264", "h264")
        self.codec.addItem("H.265 / HEVC (if available)", "h265")
        self.codec.setCurrentIndex(self.codec.findData(settings.codec))
        form.addRow("Codec", self.codec)
        self.hardware = QComboBox()
        for title, value in (("Auto", "auto"), ("NVIDIA NVENC", "nvenc"), ("CPU", "cpu")):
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
        layout.addWidget(self.form_widget)
        self.detect_button = QPushButton("Detect Encoders")
        self.detect_button.clicked.connect(self.detect_encoders)
        layout.addWidget(self.detect_button)
        self.capabilities = QLabel("Detection lists encoders advertised by FFmpeg; NVENC still requires a usable GPU/driver.")
        self.capabilities.setWordWrap(True)
        self.capabilities.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.capabilities)
        quality_note = QLabel("Quality uses CPU CRF or NVENC CQ; values are approximate across encoders. "
                              "Video output is 8-bit with 4:2:0 chroma subsampling.")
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
        supported = ("libx264", "libx265", "h264_nvenc", "hevc_nvenc")
        advertised = set(capabilities.encoders)
        names = ", ".join(name for name in supported if name in advertised) or "None"
        self.capabilities.setText(f"{capabilities.ffmpeg_path}\nAvailable supported encoders (advertised): {names}\n"
                                  "Advertised NVENC does not guarantee that GPU encoding can run.")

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
        return VideoSettings(resolution=self.resolution.currentData(), fps=self.fps.currentData(),
            codec=self.codec.currentData(), hardware=self.hardware.currentData(),
            quality=self.quality.value(), fit=self.fit.currentData(), ffmpeg_path=self.ffmpeg_path.text().strip())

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
