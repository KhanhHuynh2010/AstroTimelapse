"""Video settings and asynchronous FFmpeg encoder discovery."""
import logging
import os
from pathlib import Path
from threading import Event

from PySide6.QtCore import QThread, Signal, Qt
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QComboBox, QSpinBox, QDialogButtonBox,
    QFileDialog, QMessageBox, QSlider, QWidget)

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


# Encoder quality values (CRF / CQ / QP); approximate across encoders.
QUALITY_PRESETS = (("Highest — largest file (14)", 14), ("High (18)", 18), ("Standard (20)", 20),
                   ("Smaller file (24)", 24), ("Smallest (28)", 28))


class VideoRenderDialog(QDialog):
    def __init__(self, folder, settings, parent=None, frame_count=0):
        super().__init__(parent)
        self.setWindowTitle("Render timelapse video")
        self.resize(680, 640)
        self.initial = settings
        self.frame_count = frame_count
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
        for title, value in (("1080p — 1920 × 1080", "1080p"), ("1440p — 2560 × 1440", "1440p"),
                             ("4K UHD — 3840 × 2160", "4k"), ("Vertical 1080 × 1920", "1080p-vertical"),
                             ("Vertical 4K — 2160 × 3840", "4k-vertical"),
                             ("Source size (first frame)", "source")):
            self.resolution.addItem(title, value)
        self.resolution.setCurrentIndex(self.resolution.findData(settings.resolution))
        self.resolution.setToolTip("Source size uses the first frame's own dimensions. Very large frames "
                                   "can exceed what a GPU encoder accepts; Auto then falls back to CPU.")
        form.addRow("Resolution", self.resolution)
        self.fps = QSpinBox()
        self.fps.setRange(MIN_FPS, MAX_FPS)
        self.fps.setSuffix(" FPS")
        self.fps.setValue(settings.fps)
        self.fps.setToolTip("Common rates: 24, 25, 30, 60. Lower values make the timelapse slower.")
        self.length = QLabel()
        self.length.setObjectName("mutedLabel")
        rate = QHBoxLayout()
        rate.addWidget(self.fps)
        rate.addWidget(self.length, 1)
        form.addRow("Frame rate", rate)
        self.fps.valueChanged.connect(self.update_length)
        self.update_length()
        self.codec = QComboBox()
        self.codec.addItem("H.264 (most compatible)", "h264")
        self.codec.addItem("H.265 / HEVC (if available)", "h265")
        self.codec.setCurrentIndex(self.codec.findData(settings.codec))
        form.addRow("Codec", self.codec)
        self.bit_depth = QComboBox()
        self.bit_depth.addItem("8-bit", 8)
        self.bit_depth.addItem("10-bit — smoother dark gradients (H.265 only)", 10)
        self.bit_depth.setCurrentIndex(self.bit_depth.findData(settings.bit_depth))
        self.bit_depth.setToolTip("10-bit HEVC reduces banding in night skies. Older players and some "
                                  "phones or TVs cannot play it; NVIDIA 10-bit output is untested.")
        form.addRow("Bit depth", self.bit_depth)
        self.codec.currentIndexChanged.connect(self.codec_changed)
        self.codec_changed()
        self.hardware = QComboBox()
        for title, value in (("Auto (GPU if it works, else CPU)", "auto"), ("NVIDIA NVENC", "nvenc"),
                             ("AMD AMF (Radeon)", "amf"), ("CPU", "cpu")):
            self.hardware.addItem(title, value)
        self.hardware.setCurrentIndex(self.hardware.findData(settings.hardware))
        form.addRow("Encoder", self.hardware)
        self.quality = QSpinBox()
        self.quality.setRange(0, 51)
        self.quality.setValue(settings.quality)
        self.quality.setToolTip("Encoder quality value: lower is better quality and a larger file.")
        self.quality_preset = QComboBox()
        for title, value in QUALITY_PRESETS:
            self.quality_preset.addItem(title, value)
        self.quality_preset.addItem("Custom", None)
        quality = QHBoxLayout()
        quality.addWidget(self.quality_preset, 1)
        quality.addWidget(self.quality)
        form.addRow("Quality", quality)
        self.quality_preset.activated.connect(self.preset_chosen)
        self.quality.valueChanged.connect(self.quality_changed)
        self.quality_changed(settings.quality)
        self.fit = QComboBox()
        self.fit.addItem("Fit with black padding", "pad")
        self.fit.addItem("Fill and crop edges", "crop")
        self.fit.setCurrentIndex(self.fit.findData(settings.fit))
        form.addRow("Aspect ratio", self.fit)
        self.crop_position = QSlider(Qt.Orientation.Horizontal)
        self.crop_position.setRange(0, 100)
        self.crop_position.setValue(round(settings.crop_position * 100))
        self.crop_position.setToolTip("Which part of the picture is kept when cropping: left end keeps the "
                                      "top (or left) edge, right end keeps the bottom (or right) edge.")
        self.crop_label = QLabel()
        self.crop_label.setObjectName("mutedLabel")
        self.crop_label.setMinimumWidth(130)
        self.quality.setMinimumWidth(64)
        crop = QHBoxLayout()
        crop.addWidget(self.crop_position, 1)
        crop.addWidget(self.crop_label)
        form.addRow("Crop position", crop)
        self.crop_position.valueChanged.connect(self.crop_changed)
        self.fit.currentIndexChanged.connect(self.crop_changed)
        self.crop_changed()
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
                              "Video output uses 4:2:0 chroma subsampling. "
                              "Music is encoded as AAC and cut to the video length with the start and fades "
                              "set in the Music tab; shorter music ends in silence.")
        quality_note.setWordWrap(True)
        layout.addWidget(quality_note)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Start Render")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def update_length(self):
        if self.frame_count:
            seconds = self.frame_count / self.fps.value()
            self.length.setText(f"{self.frame_count} frames → {int(seconds // 60)}:{seconds % 60:04.1f} of video")

    def codec_changed(self):
        # 10-bit exists only for H.265; H.264 always renders 8-bit.
        hevc = self.codec.currentData() == "h265"
        if not hevc:
            self.bit_depth.setCurrentIndex(self.bit_depth.findData(8))
        self.bit_depth.setEnabled(hevc)

    def preset_chosen(self, index):
        value = self.quality_preset.itemData(index)
        if value is not None:
            self.quality.setValue(value)

    def quality_changed(self, value):
        index = self.quality_preset.findData(value)
        self.quality_preset.setCurrentIndex(index if index >= 0 else self.quality_preset.count() - 1)

    def crop_changed(self):
        cropping = self.fit.currentData() == "crop"
        self.crop_position.setEnabled(cropping)
        value = self.crop_position.value()
        self.crop_label.setText("Centre" if value == 50 else "Top / left edge" if value == 0 else
                                "Bottom / right edge" if value == 100 else f"{value}% from top/left")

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
            audio_fade_in=self.initial.audio_fade_in, audio_fade_out=self.initial.audio_fade_out,
            bit_depth=self.bit_depth.currentData(), crop_position=self.crop_position.value() / 100)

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
