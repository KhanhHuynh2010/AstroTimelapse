from dataclasses import replace
import json
import logging
from pathlib import Path
import sys
from threading import Event

from PySide6.QtCore import QSettings, QThread, Signal, Qt, QSize, QStandardPaths, QTimer
from PySide6.QtGui import QAction, QImage, QIcon, QKeySequence
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
    QHBoxLayout, QSplitter, QListWidget, QListWidgetItem, QLabel, QPushButton,
    QSlider, QFileDialog, QMessageBox, QProgressBar, QSizePolicy, QSpinBox, QTabWidget,
    QDoubleSpinBox, QComboBox)

from astrolapse.core.sequence_manager import PreviewCache, scan, Cancelled
from astrolapse.core.project_manager import save_project, load_project
from astrolapse.core.luminance_analyzer import Analysis, analyze_sequence, smooth_brightness
from astrolapse.core.luminance_analyzer import source_signature
from astrolapse.core.crop_geometry import CROP_ASPECTS, aspect_ratio, normalized_ratio, reshape_crop
from PIL import Image

from astrolapse.core.deflicker_engine import (DeflickerSettings, calculate_corrections,
                                             exposure_lut_8bit, load_corrected_preview)
from astrolapse.export.image_exporter import ExportSettings, export_sequence
from astrolapse.export.video_encoder import (AUDIO_EXTENSIONS, MAX_FPS, MIN_FPS, VideoSettings,
                                             render_video)
from astrolapse.core.raw_decoder import RawSettings, RAW_EXTENSIONS
from astrolapse.export.music import load_waveform
from astrolapse.export.video_encoder import MAX_AUDIO_FADE, crop_box
from .image_viewer import ImageViewer
from .luminance_chart import LuminanceChart
from .frame_table import FrameTable
from .playback import Playback
from .soundtrack import SoundtrackWidget
from .deflicker_panel import DeflickerPanel
from .export_dialog import ImageExportDialog
from .video_dialog import VideoRenderDialog
from .raw_dialog import RawSettingsDialog
from .app_icon import apply_app_icon, set_windows_app_id
from .theme import apply_theme, section_title

log = logging.getLogger(__name__)


def _raw_options(paths, settings):
    """Keep the existing non-RAW worker API while forwarding RAW snapshots."""
    return {"raw_settings": settings} if any(Path(path).suffix.lower() in RAW_EXTENSIONS for path in paths) else {}


class ImportWorker(QThread):
    progress = Signal(int, int, str)
    result = Signal(object)
    error = Signal(str)

    def __init__(self, folder, cache, ordered=None, raw_settings=None):
        super().__init__()
        self.folder, self.cache, self.ordered = folder, cache, ordered
        self.raw_settings = raw_settings
        self.cancel = Event()

    def run(self):
        try:
            self.result.emit(scan(self.folder, self.cache, self.cancel,
                                  self.progress.emit, self.ordered, raw_settings=self.raw_settings))
        except Cancelled:
            pass
        except Exception as error:
            log.exception("Import failed")
            self.error.emit(str(error))


class PreviewWorker(QThread):
    result = Signal(int, object, str)

    def __init__(self, token, path, cache, ev=None, signature=None, raw_key=None, quick=False,
                 full=False):
        super().__init__()
        self.token, self.path, self.cache = token, path, cache
        self.ev, self.signature = ev, signature
        self.raw_key = raw_key
        # Full: the whole frame at source resolution, for the zoomed viewer.
        self.full = full
        # Quick: correct the cached 8-bit preview (as playback does) while the
        # slider is dragged; the full-precision preview follows on release.
        self.quick = quick

    @staticmethod
    def _to_qimage(preview):
        return QImage(preview.tobytes(), preview.width, preview.height,
                      preview.width * 3, QImage.Format.Format_RGB888).copy()

    def _original(self):
        if self.full and Path(self.path).suffix.lower() not in RAW_EXTENSIONS:
            try:
                return self._to_qimage(load_corrected_preview(Path(self.path), 0.0, size=None).convert("RGB"))
            except Exception:
                # E.g. a non-sRGB profile: still browsable from the cached preview.
                log.info("Full-resolution original unavailable for %s; using the preview", self.path,
                         exc_info=True)
        # RAW originals stay the camera's embedded preview at any zoom.
        return QImage(str(self.cache.get(Path(self.path))))

    def run(self):
        try:
            if self.ev is None:
                image = self._original()
            elif self.quick:
                with Image.open(self.cache.get(Path(self.path))) as cached:
                    preview = cached.convert("RGB")
                if self.ev != 0:
                    preview = preview.point(exposure_lut_8bit(self.ev).tolist() * 3)
                image = QImage(preview.tobytes(), preview.width, preview.height,
                               preview.width * 3, QImage.Format.Format_RGB888).copy()
            else:
                if self.signature != source_signature(self.path):
                    raise ValueError("Source changed since analysis; analyze again")
                if Path(self.path).suffix.lower() in RAW_EXTENSIONS and self.cache.raw_settings.cache_key() != self.raw_key:
                    raise ValueError("RAW processing profile changed; analyze again")
                options = _raw_options([self.path], self.cache.raw_settings)
                if self.full:
                    options["size"] = None
                preview = load_corrected_preview(Path(self.path), self.ev, **options).convert("RGB")
                if self.signature != source_signature(self.path):
                    raise ValueError("Source changed during preview; analyze again")
                if Path(self.path).suffix.lower() in RAW_EXTENSIONS and self.cache.raw_settings.cache_key() != self.raw_key:
                    raise ValueError("RAW processing profile changed; analyze again")
                pixels = preview.tobytes()
                image = QImage(pixels, preview.width, preview.height,
                               preview.width * 3, QImage.Format.Format_RGB888).copy()
            if image.isNull():
                raise ValueError("Cannot decode cached preview")
            self.result.emit(self.token, image, "")
        except Exception as error:
            log.exception("Preview failed: %s", self.path)
            self.result.emit(self.token, QImage(), str(error))


class AnalysisWorker(QThread):
    progress = Signal(int, int, str)
    result = Signal(object)
    error = Signal(str)

    def __init__(self, paths, window, previous=None, raw_settings=None):
        super().__init__()
        self.paths, self.window, self.previous = list(paths), window, previous
        self.raw_settings = raw_settings
        self.cancel = Event()

    def run(self):
        try:
            if self.previous and self.previous.matches_sources(self.paths, **_raw_options(self.paths, self.raw_settings)):
                analysis = Analysis(self.previous.frames,
                    smooth_brightness([f.brightness for f in self.previous.frames], self.window),
                    self.previous.signatures, self.window,
                    raw_settings_key=getattr(self.previous, "raw_settings_key", None))
            else:
                analysis = analyze_sequence(self.paths, self.cancel, self.progress.emit, self.window,
                                            **_raw_options(self.paths, self.raw_settings))
            if not self.cancel.is_set():
                self.result.emit(analysis)
        except Cancelled:
            pass
        except Exception as error:
            log.exception("Analysis failed")
            self.error.emit(str(error))


class ExportWorker(QThread):
    progress = Signal(int, int, str)
    result = Signal(object)
    error = Signal(str)

    def __init__(self, sequence, destination, settings):
        super().__init__()
        self.paths = list(sequence.frames)
        self.analysis = sequence.analysis
        self.raw_settings = sequence.raw_settings
        self.deflicker_settings = DeflickerSettings.from_dict(sequence.deflicker_settings.to_dict())
        self.destination, self.settings = Path(destination), settings
        self.cancel = Event()

    def run(self):
        try:
            result = export_sequence(self.paths, self.analysis, self.deflicker_settings,
                                     self.destination, self.settings, self.cancel, self.progress.emit,
                                     **_raw_options(self.paths, self.raw_settings))
            self.result.emit(result)
        except Cancelled:
            pass
        except Exception as error:
            log.exception("Image export failed")
            self.error.emit(str(error))


class WaveformWorker(QThread):
    result = Signal(str, object, str)

    def __init__(self, ffmpeg_path, audio_path):
        super().__init__()
        self.ffmpeg_path, self.audio_path = ffmpeg_path, audio_path
        self.cancel = Event()

    def run(self):
        try:
            waveform = load_waveform(self.ffmpeg_path, self.audio_path, cancel=self.cancel)
            self.result.emit(self.audio_path, waveform, "")
        except Cancelled:
            pass
        except Exception as error:
            log.warning("Cannot read music waveform", exc_info=True)
            self.result.emit(self.audio_path, None, str(error))


class VideoWorker(QThread):
    progress = Signal(int, int, str)
    result = Signal(object)
    error = Signal(str)

    def __init__(self, sequence, destination, settings):
        super().__init__()
        self.paths = list(sequence.frames)
        self.analysis = sequence.analysis
        self.raw_settings = sequence.raw_settings
        self.deflicker_settings = DeflickerSettings.from_dict(sequence.deflicker_settings.to_dict())
        self.destination = Path(destination)
        self.settings = VideoSettings.from_dict(settings.to_dict())
        self.cancel = Event()

    def run(self):
        try:
            result = render_video(self.paths, self.analysis, self.deflicker_settings,
                                  self.destination, self.settings, self.cancel, self.progress.emit,
                                  **_raw_options(self.paths, self.raw_settings))
            self.result.emit(result)
        except Cancelled:
            pass
        except Exception as error:
            log.exception("Video render failed")
            self.error.emit(str(error))


# Video choices remembered between projects; music belongs to one project.
_VIDEO_DEFAULT_KEYS = ("resolution", "fps", "codec", "hardware", "quality", "fit", "ffmpeg_path",
                       "bit_depth")


class MainWindow(QMainWindow):
    def __init__(self, cache_root=None, settings=None):
        """settings: optional QSettings for window layout, last folders and
        default export/video choices. Without it nothing is remembered."""
        super().__init__()
        self.app_settings = settings
        self.setWindowTitle("AstroLapse — Timelapse editor")
        self.resize(1200, 800)
        root = cache_root or Path(QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.CacheLocation)) / "previews"
        self.raw_settings = RawSettings()
        self.cache = PreviewCache(Path(root), raw_settings=self.raw_settings)
        self.pending_cache = None
        self.pending_raw_settings = None
        self.pending_dirty = False
        self.sequence = None
        self.current = 0
        self.project_path = None
        self.dirty = False
        self.import_worker = None
        self.analysis_worker = None
        self.export_worker = None
        self.export_outcome = None
        self.video_worker = None
        self.video_outcome = None
        self.pending_analysis = None
        self.pending_window = 21
        self.pending_warnings = []
        self.pending_deflicker = None
        self.pending_export_settings = None
        self.pending_video_settings = None
        self.preview_worker = None
        self.pending_preview = None
        self.preview_token = 0
        self.corrections = []
        self.restore_index = 0
        self.pending_project = None
        self.thumbnails = []
        # "export" or "render": open that dialog once a requested analysis completes.
        self.after_analysis = None
        apply_theme()
        toolbar = self.addToolBar("Project")
        toolbar.setMovable(False)
        toolbar.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)

        def make_action(title, callback, shortcut, tip):
            action = QAction(title, self)
            if shortcut:
                action.setShortcut(shortcut)
                tip += f" ({QKeySequence(shortcut).toString(QKeySequence.SequenceFormat.NativeText)})"
            action.setToolTip(tip)
            action.triggered.connect(callback)
            return action

        # self.actions keeps New, Open, Import, Save in this order (index 3 is Save).
        self.actions = [
            make_action("New", self.new_project, QKeySequence.StandardKey.New, "Start a new project"),
            make_action("Open", self.open_project, QKeySequence.StandardKey.Open, "Open a saved project"),
            make_action("Import Images", self.import_folder, "Ctrl+I", "Import a folder of images"),
            make_action("Save", self.save, QKeySequence.StandardKey.Save, "Save the project")]
        self.analyze_action = make_action("Analyze", lambda: self.start_analysis(), "F5",
                                          "Measure the brightness of every frame")
        self.export_action = make_action("Export Images", self.export_images, "Ctrl+E",
                                         "Export the corrected frames as TIFF or JPEG")
        self.render_action = make_action("Render Video", self.render_images, "Ctrl+R",
                                         "Render the corrected sequence to an MP4 video")
        self.music_action = make_action("Import Music", self.import_music, "Ctrl+M",
                                        "Add a soundtrack to the video")
        self.raw_action = make_action("RAW Settings", self.edit_raw_settings, None,
                                      "RAW development settings")
        new_action, open_action, import_action, save_action = self.actions
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        for entry in (new_action, open_action, save_action, None, import_action, self.music_action,
                      self.raw_action, spacer, self.export_action,
                      self.render_action):
            if entry is None:
                toolbar.addSeparator()
            elif isinstance(entry, QWidget):
                toolbar.addWidget(entry)
            else:
                toolbar.addAction(entry)
        toolbar.widgetForAction(self.render_action).setObjectName("primaryAction")
        splitter = self.splitter = QSplitter()
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(1)
        left = QWidget()
        left.setObjectName("sidePanel")
        left.setMinimumWidth(240)
        left.setMaximumWidth(420)
        layout = QVBoxLayout(left)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        self.info = QLabel("No sequence loaded")
        self.info.setWordWrap(True)
        self.warnings = QLabel()
        self.warnings.setObjectName("warningLabel")
        self.warnings.setWordWrap(True)
        self.browser = QListWidget()
        self.browser.setIconSize(QSize(128, 80))
        self.browser.setUniformItemSizes(True)
        self.browser.currentRowChanged.connect(self.navigate)
        layout.addWidget(section_title("Sequence"))
        layout.addWidget(self.info)
        layout.addWidget(self.warnings)
        layout.addWidget(section_title("Frames"))
        layout.addWidget(self.browser, 1)
        right = QWidget()
        content = QVBoxLayout(right)
        content.setContentsMargins(12, 12, 12, 8)
        content.setSpacing(8)
        self.viewer = ImageViewer()
        content.addWidget(self.viewer, 1)
        self.preview_source = QLabel()
        self.preview_source.setObjectName("mutedLabel")
        self.preview_source.setWordWrap(True)
        content.addWidget(self.preview_source)
        navigation = QHBoxLayout()
        navigation.setSpacing(8)
        self.previous = QPushButton("◀")
        self.next = QPushButton("▶")
        self.previous.setToolTip("Previous frame (Left)")
        self.next.setToolTip("Next frame (Right)")
        for button in (self.previous, self.next):
            button.setFixedWidth(40)
        self.previous.clicked.connect(lambda: self.navigate(self.current - 1))
        self.next.clicked.connect(lambda: self.navigate(self.current + 1))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.valueChanged.connect(self.navigate)
        self.slider.sliderReleased.connect(self.slider_released)
        self.frame_label = QLabel("0 / 0")
        self.frame_label.setObjectName("valueLabel")
        self.play_button = QPushButton("Play")
        self.play_button.setObjectName("primaryButton")
        self.play_button.setMinimumWidth(76)
        self.play_button.setToolTip("Play the sequence at the video frame rate (Space)")
        self.play_button.clicked.connect(self.toggle_playback)
        self.music_label = QLabel()
        self.music_label.setObjectName("mutedLabel")
        self.zoom_button = QPushButton("Fit")
        self.zoom_button.setMinimumWidth(64)
        self.zoom_button.setToolTip("Switch between fitting the frame and 100% (one source pixel per "
                                    "screen pixel). In the viewer: wheel zooms, drag pans, "
                                    "double-click toggles.")
        self.zoom_button.clicked.connect(lambda: self.viewer.toggle_actual_size())
        self.viewer.zoom_changed.connect(lambda: self.zoom_button.setText(self.viewer.zoom_text()))
        self.viewer.detail_needed.connect(self.viewer_needs_detail)
        self.viewer.crop_changed.connect(self.crop_edited)
        self.crop_shape = QComboBox()
        self.crop_shape.addItem("No crop", "")
        self.crop_shape.addItem("Crop: original shape", "original")
        for name in CROP_ASPECTS:
            self.crop_shape.addItem(f"Crop: {name}", name)
        self.crop_shape.setToolTip("Frame the video before rendering. Choose a shape, then drag inside the "
                                   "frame to move it or drag a corner to resize it. The crop applies to "
                                   "every frame of the video; source images and exported images are not cropped.")
        self.crop_shape.currentIndexChanged.connect(self.crop_shape_changed)
        self.crop_button = QPushButton("Edit crop")
        self.crop_button.setCheckable(True)
        self.crop_button.setMinimumWidth(84)  # "Edit crop" and "Done" without moving the row.
        self.crop_button.setToolTip("Edit: show the whole frame with the crop on top.\n"
                                    "Done: show only the cropped picture, as in the rendered video.")
        self.crop_button.toggled.connect(self.crop_edit_toggled)
        self.speed = QSpinBox()
        self.speed.setRange(MIN_FPS, MAX_FPS)
        self.speed.setSuffix(" FPS")
        self.speed.setValue(VideoSettings().fps)
        self.speed.setToolTip("Timelapse speed: frames shown per second in playback and the rendered video. "
                              "Lower is slower and longer. Can be changed while playing.")
        self.speed.valueChanged.connect(self.speed_changed)
        self.playback = Playback(self)
        self.playback.frame_ready.connect(self.show_playback_frame)
        self.playback.finished.connect(self.playback_finished)
        self.playback.music_error.connect(lambda message: self.statusBar().showMessage(message, 15000))
        for widget in (self.play_button, self.previous, self.slider, self.next, self.frame_label,
                       self.speed, self.zoom_button, self.crop_shape, self.crop_button):
            navigation.addWidget(widget, 1 if widget is self.slider else 0)
        content.addLayout(navigation)
        analysis_controls = QHBoxLayout()
        analysis_controls.setSpacing(8)
        smoothing_label = QLabel("Smoothing window")
        smoothing_label.setObjectName("mutedLabel")
        analysis_controls.addWidget(smoothing_label)
        self.smoothing = QSpinBox()
        self.smoothing.setRange(3, 501)
        self.smoothing.setSingleStep(2)
        self.smoothing.setValue(21)
        self.smoothing.setSuffix(" frames")
        self.smoothing.setToolTip("How many neighbouring frames shape the target brightness curve. "
                                  "Larger is smoother; must be odd.")
        self.smoothing.editingFinished.connect(self.smoothing_changed)
        analysis_controls.addWidget(self.smoothing)
        analysis_controls.addStretch(1)
        analysis_controls.addWidget(self.music_label)
        content.addLayout(analysis_controls)
        self.chart = LuminanceChart()
        self.chart.frame_selected.connect(self.navigate)
        self.frame_table = FrameTable()
        self.frame_table.frame_selected.connect(self.navigate)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.chart, "Luminance graph")
        self.tabs.addTab(self.frame_table, "Frames")
        self.tabs.addTab(self.build_music_tab(), "Music")
        content.addWidget(self.tabs)
        self.analysis_info = QLabel("No analysis yet")
        self.analysis_info.setObjectName("mutedLabel")
        self.analysis_info.setWordWrap(True)
        content.addWidget(self.analysis_info)
        self.deflicker = DeflickerPanel()
        self.deflicker.settings_changed.connect(self.deflicker_changed)
        self.deflicker.mode_changed.connect(self.request_preview)
        self.deflicker.analyze_button.setToolTip(self.analyze_action.toolTip())
        self.deflicker.analyze_button.clicked.connect(self.analyze_action.trigger)
        # Not on the toolbar any more; registered on the window so F5 still works.
        self.addAction(self.analyze_action)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.addWidget(self.deflicker)
        splitter.setSizes([270, 760, 250])
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        self.setCentralWidget(splitter)
        self.progress = QProgressBar()
        self.progress.hide()
        self.cancel_button = QPushButton("Cancel import")
        self.cancel_button.clicked.connect(self.cancel_import)
        self.cancel_button.hide()
        self.statusBar().addPermanentWidget(self.progress)
        self.statusBar().addPermanentWidget(self.cancel_button)
        for key, offset in [(Qt.Key.Key_Left, -1), (Qt.Key.Key_Right, 1)]:
            action = QAction(self)
            action.setShortcut(QKeySequence(key))
            action.triggered.connect(lambda checked=False, step=offset: self.navigate(self.current + step))
            self.addAction(action)
        play_action = QAction(self)
        play_action.setShortcut(QKeySequence(Qt.Key.Key_Space))
        play_action.triggered.connect(self.toggle_playback)
        self.addAction(play_action)
        self.update_controls()
        self.restore_window()

    # Remembered application settings ----------------------------------------
    def stored(self, key, default=None):
        return default if self.app_settings is None else self.app_settings.value(key, default)

    def store(self, key, value):
        if self.app_settings is not None:
            self.app_settings.setValue(key, value)

    def stored_folder(self, key):
        """A remembered folder that still exists, else an empty string."""
        folder = self.stored(key, "")
        return folder if isinstance(folder, str) and folder and Path(folder).is_dir() else ""

    def restore_window(self):
        geometry, splitter = self.stored("window/geometry"), self.stored("window/splitter")
        if geometry is not None:
            self.restoreGeometry(geometry)
        if splitter is not None:
            self.splitter.restoreState(splitter)

    def default_video_settings(self):
        """Last used resolution/encoder choices; invalid stored data is ignored."""
        try:
            data = json.loads(self.stored("defaults/video", "") or "{}")
            return VideoSettings.from_dict({key: data[key] for key in _VIDEO_DEFAULT_KEYS if key in data})
        except (ValueError, TypeError, AttributeError):
            return VideoSettings()

    def default_export_settings(self):
        try:
            return ExportSettings.from_dict(json.loads(self.stored("defaults/export", "") or "{}"))
        except (ValueError, TypeError):
            return ExportSettings()

    def update_controls(self):
        importing = self.import_worker is not None
        busy = importing or self.analysis_worker is not None or self.export_worker is not None or self.video_worker is not None
        count = len(self.sequence.frames) if self.sequence else 0
        for action in self.actions:
            action.setEnabled(not busy)
        self.actions[3].setEnabled(bool(count) and not busy)
        self.analyze_action.setEnabled(bool(count) and not busy)
        analyzed = bool(self.sequence and self.sequence.analysis)
        # Without analysis these actions analyze first, then open their dialog.
        self.export_action.setEnabled(bool(count) and not busy)
        self.render_action.setEnabled(self.export_action.isEnabled())
        self.raw_action.setEnabled(not busy)
        self.deflicker.analyze_button.setEnabled(self.analyze_action.isEnabled())
        self.deflicker.controls.setEnabled(analyzed and not busy)
        self.smoothing.setEnabled(bool(count) and not busy)
        self.browser.setEnabled(not importing)
        self.chart.setEnabled(not importing)
        self.frame_table.setEnabled(not importing)
        self.slider.setEnabled(bool(count) and not importing)
        self.previous.setEnabled(self.current > 0 and not importing)
        self.next.setEnabled(self.current < count - 1 and not importing)
        self.play_button.setEnabled(bool(count) and not busy)
        self.speed.setEnabled(bool(count) and not busy)
        self.play_button.setText("Pause" if self.playback.playing else "Play")
        self.music_action.setEnabled(bool(count) and not busy)
        self.crop_shape.setEnabled(bool(count) and not busy)
        self.crop_button.setEnabled(bool(count) and not busy and self.viewer.crop is not None)

    def confirm_discard(self):
        if not self.dirty:
            return True
        answer = QMessageBox.question(self, "Unsaved project", "Save the current project?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard |
            QMessageBox.StandardButton.Cancel)
        if answer == QMessageBox.StandardButton.Save:
            return self.save()
        return answer == QMessageBox.StandardButton.Discard

    def new_project(self):
        self.stop_playback()
        if self.import_worker or self.analysis_worker or self.export_worker or self.video_worker:
            return
        if not self.confirm_discard():
            return
        self.sequence = None
        self.current = 0
        self.project_path = None
        self.pending_preview = None
        self.preview_token += 1
        self.corrections = []
        self.dirty = False
        self.browser.clear()
        self.slider.setRange(0, 0)
        self.info.setText("No sequence loaded")
        self.info.setToolTip("")
        self.warnings.clear()
        self.frame_label.setText("0 / 0")
        self.viewer.message("Import an image folder to begin")
        self.chart.set_analysis(None)
        self.chart.set_corrected(None)
        self.frame_table.set_sequence(None)
        self.music_label.clear()
        self.refresh_soundtrack()
        self.sync_crop(editing=False)
        self.preview_source.clear()
        self.analysis_info.setText("No analysis yet")
        self.set_smoothing(21)
        self.deflicker.set_settings(DeflickerSettings())
        self.deflicker.mode.blockSignals(True)
        self.deflicker.mode.setCurrentIndex(0)
        self.deflicker.mode.blockSignals(False)
        self.deflicker.ev_label.setText("Analyze to calculate correction")
        self.update_controls()

    def import_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Import image sequence",
                                                  self.stored_folder("folders/import"))
        if folder and self.confirm_discard():
            # Remember the parent: the next sequence is usually a sibling folder.
            self.store("folders/import", str(Path(folder).parent))
            self.start_import(Path(folder))

    def start_import(self, folder, ordered=None, current=0, project=None,
                     analysis=None, smoothing_window=21, warnings=None,
                     deflicker_settings=None, export_settings=None, video_settings=None,
                     raw_settings=None, mark_dirty=False):
        self.stop_playback()
        if self.import_worker or self.analysis_worker or self.export_worker or self.video_worker:
            return
        self.pending_analysis, self.pending_window = analysis, smoothing_window
        self.pending_warnings = list(warnings or [])
        self.pending_deflicker = deflicker_settings
        self.pending_export_settings = export_settings
        self.pending_video_settings = video_settings
        self.pending_raw_settings = raw_settings if raw_settings is not None else self.raw_settings
        self.pending_dirty = mark_dirty
        self.pending_cache = PreviewCache(self.cache.root, raw_settings=self.pending_raw_settings)
        self.restore_index, self.pending_project = current, project
        self.thumbnails = []
        self.import_worker = ImportWorker(folder, self.pending_cache, ordered, self.pending_raw_settings)
        self.import_worker.progress.connect(self.import_progress)
        self.import_worker.result.connect(self.import_complete)
        self.import_worker.error.connect(self.show_error)
        self.import_worker.finished.connect(self.import_finished)
        self.progress.setRange(0, 0)
        self.progress.show()
        self.cancel_button.show()
        self.cancel_button.setText("Cancel import")
        self.statusBar().showMessage("Scanning sequence…")
        self.update_controls()
        self.import_worker.start()

    def import_progress(self, done, total, thumbnail):
        self.thumbnails.append(thumbnail)
        self.progress.setRange(0, total)
        self.progress.setValue(done)

    def import_complete(self, sequence):
        if self.import_worker.cancel.is_set():
            return
        self.sequence = sequence
        # Scan returns the settings with as-shot white balance locked for this sequence.
        self.raw_settings = sequence.raw_settings
        self.cache = self.pending_cache
        sequence.smoothing_window = self.pending_window
        sequence.deflicker_settings = self.pending_deflicker or DeflickerSettings()
        sequence.export_settings = self.pending_export_settings or self.default_export_settings()
        sequence.video_settings = self.pending_video_settings or self.default_video_settings()
        if self.pending_analysis and self.pending_analysis.matches_sources(sequence.frames,
                **_raw_options(sequence.frames, sequence.raw_settings)):
            sequence.analysis = self.pending_analysis
        elif self.pending_analysis:
            sequence.warnings.append("Saved analysis discarded because source files, RAW settings or the analysis method changed; analyze again")
        sequence.warnings.extend(w for w in self.pending_warnings if w not in sequence.warnings)
        self.pending_analysis = None
        self.set_smoothing(sequence.smoothing_window)
        self.chart.set_analysis(sequence.analysis)
        self.deflicker.set_settings(sequence.deflicker_settings)
        self.frame_table.set_sequence(sequence)
        if self.pending_project is None:
            self.deflicker.mode.blockSignals(True)
            self.deflicker.mode.setCurrentIndex(0)
            self.deflicker.mode.blockSignals(False)
        self.refresh_corrections()
        self.project_path = self.pending_project
        self.dirty = self.pending_dirty or self.project_path is None
        self.browser.blockSignals(True)
        self.browser.clear()
        for index, path in enumerate(sequence.frames):
            item = QListWidgetItem(Path(path).name)
            if self.thumbnails[index]:
                item.setIcon(QIcon(self.thumbnails[index]))
            item.setToolTip(path)
            self.browser.addItem(item)
        self.browser.blockSignals(False)
        self.slider.blockSignals(True)
        self.slider.setRange(0, len(sequence.frames) - 1)
        self.slider.blockSignals(False)
        formats = ", ".join(sorted({Path(p).suffix.upper() for p in sequence.frames}))
        sizes = ", ".join(f"{w}×{h}" for w, h in sorted(set(sequence.sizes)))
        # The folder name is enough at a glance; the full path is in the tooltip.
        self.info.setText(f"{Path(sequence.folder).name}\n{len(sequence.frames)} frames  ·  {formats}  ·  {sizes}\n"
                          f"{Path(sequence.frames[0]).name} → {Path(sequence.frames[-1]).name}")
        self.info.setToolTip(sequence.folder)
        self.warnings.setText("\n".join(sequence.warnings[:6]) +
                              (f"\n… {len(sequence.warnings)} warnings total" if len(sequence.warnings) > 6 else ""))
        self.warnings.setToolTip("\n".join(sequence.warnings))
        self.update_music_label()
        self.sync_crop(editing=False)
        self.navigate(self.restore_index)
        self.dirty = self.pending_dirty or self.project_path is None

    def import_finished(self):
        worker = self.import_worker
        self.import_worker = None
        self.pending_cache = None
        worker.deleteLater()
        self.progress.hide()
        self.cancel_button.hide()
        self.statusBar().showMessage("Import cancelled" if worker.cancel.is_set() else "Ready")
        self.update_controls()

    def cancel_import(self):
        worker = self.import_worker or self.analysis_worker or self.export_worker or self.video_worker
        if worker:
            worker.cancel.set()
            self.statusBar().showMessage("Cancelling after the current image…")

    def edit_raw_settings(self):
        if self.import_worker or self.analysis_worker or self.export_worker or self.video_worker:
            return
        dialog = RawSettingsDialog(self.raw_settings, self)
        if dialog.exec():
            self.apply_raw_settings(dialog.settings())

    def apply_raw_settings(self, settings):
        if self.import_worker or self.analysis_worker or self.export_worker or self.video_worker:
            return
        settings = RawSettings.from_dict(settings.to_dict())
        if settings == self.raw_settings:
            return
        if self.sequence and any(Path(path).suffix.lower() in RAW_EXTENSIONS for path in self.sequence.frames):
            self.start_import(Path(self.sequence.folder), self.sequence.frames, self.current, self.project_path,
                analysis=None, smoothing_window=self.sequence.smoothing_window,
                deflicker_settings=self.sequence.deflicker_settings, export_settings=self.sequence.export_settings,
                video_settings=self.sequence.video_settings, raw_settings=settings, mark_dirty=True)
        else:
            self.raw_settings = settings
            self.cache = PreviewCache(self.cache.root, raw_settings=settings)
            if self.sequence:
                self.sequence.raw_settings = settings
                self.dirty = True
            self.statusBar().showMessage("RAW settings will be used for the next RAW import")

    def set_smoothing(self, value):
        self.smoothing.blockSignals(True)
        self.smoothing.setValue(value)
        self.smoothing.blockSignals(False)

    def smoothing_changed(self):
        if not self.sequence or self.import_worker or self.analysis_worker or self.export_worker or self.video_worker:
            return
        value = self.smoothing.value()
        value = value if value % 2 else min(value + 1, 501)
        self.set_smoothing(value)
        if value == self.sequence.smoothing_window:
            return
        if self.sequence.analysis:
            self.start_analysis(reuse=True)
        else:
            self.sequence.smoothing_window = value
            self.dirty = True

    def start_analysis(self, reuse=False):
        self.stop_playback()
        if not self.sequence or self.import_worker or self.analysis_worker or self.export_worker or self.video_worker:
            return
        value = self.smoothing.value()
        value = value if value % 2 else min(value + 1, 501)
        self.set_smoothing(value)
        self.analysis_worker = AnalysisWorker(self.sequence.frames, value,
            self.sequence.analysis if reuse else None, self.sequence.raw_settings)
        self.analysis_worker.progress.connect(self.analysis_progress)
        self.analysis_worker.result.connect(self.analysis_complete)
        self.analysis_worker.error.connect(self.show_error)
        self.analysis_worker.finished.connect(self.analysis_finished)
        self.progress.setRange(0, 0)
        self.progress.show()
        self.cancel_button.setText("Cancel analysis")
        self.cancel_button.show()
        self.statusBar().showMessage("Analyzing luminance…")
        self.update_controls()
        self.analysis_worker.start()

    def analysis_progress(self, done, total, filename):
        self.progress.setRange(0, total)
        self.progress.setValue(done)
        self.statusBar().showMessage(f"Analyzing {done}/{total}: {filename}")

    def analysis_complete(self, analysis):
        if self.analysis_worker.cancel.is_set():
            return
        self.sequence.analysis = analysis
        self.sequence.smoothing_window = analysis.window
        self.chart.set_analysis(analysis)
        self.refresh_corrections()
        self.dirty = True
        self.update_analysis_info()
        self.request_preview()

    def analysis_finished(self):
        worker = self.analysis_worker
        self.analysis_worker = None
        worker.deleteLater()
        action, self.after_analysis = self.after_analysis, None
        if action and not worker.cancel.is_set() and self.sequence and self.sequence.analysis:
            QTimer.singleShot(0, self.export_images if action == "export" else self.render_images)
        self.set_smoothing(self.sequence.smoothing_window)
        self.progress.hide()
        self.cancel_button.hide()
        self.statusBar().showMessage("Analysis cancelled" if worker.cancel.is_set() else "Ready")
        self.update_controls()

    def refresh_corrections(self):
        analysis = self.sequence.analysis if self.sequence else None
        self.corrections = calculate_corrections(analysis, self.sequence.deflicker_settings) if analysis else []
        estimated = [None if ev is None or frame.brightness is None else frame.brightness * 2 ** ev
                     for frame, ev in zip(analysis.frames, self.corrections)] if analysis else None
        self.chart.set_corrected(estimated)
        self.frame_table.set_analysis(analysis, self.corrections)

    def deflicker_changed(self):
        if not self.sequence or self.import_worker or self.analysis_worker or self.export_worker or self.video_worker:
            return
        self.sequence.deflicker_settings = self.deflicker.settings()
        self.refresh_corrections()
        self.dirty = True
        self.update_analysis_info()
        self.request_preview()

    def ensure_analysis(self, action):
        """Return True when export/render can proceed; otherwise analyze first."""
        if not self.sequence:
            return False
        if not self.sequence.analysis:
            self.after_analysis = action
            self.start_analysis()
            self.statusBar().showMessage(f"Analyzing first; the {action} dialog opens when analysis finishes…")
            return False
        failed = [str(index + 1) for index, ev in enumerate(self.corrections) if ev is None]
        if failed:
            reasons = list(dict.fromkeys(frame.error for frame in self.sequence.analysis.frames if frame.error))
            summary = "all frames" if len(failed) == len(self.corrections) else (
                "frames " + ", ".join(failed[:20]) + (" …" if len(failed) > 20 else ""))
            newline = chr(10)
            self.show_error(f"Cannot export or render: {summary} could not be analyzed."
                            + newline * 2 + "Reason: " + newline.join(reasons[:2]))
            return False
        return True

    def export_images(self):
        if not self.ensure_analysis("export"):
            return
        dialog = ImageExportDialog(self.sequence.folder, self.sequence.export_settings, self)
        if dialog.exec():
            self.start_export(dialog.destination(), dialog.settings())

    def start_export(self, destination, settings=None):
        self.stop_playback()
        if not self.sequence or not self.sequence.analysis or self.import_worker or self.analysis_worker or self.export_worker or self.video_worker:
            return
        settings = settings or self.sequence.export_settings
        self.sequence.export_settings = settings
        self.store("defaults/export", json.dumps(settings.to_dict()))
        self.dirty = True
        self.export_outcome = None
        self.export_worker = ExportWorker(self.sequence, destination, settings)
        self.export_worker.progress.connect(self.export_progress)
        self.export_worker.result.connect(self.export_complete)
        self.export_worker.error.connect(self.export_error)
        self.export_worker.finished.connect(self.export_finished)
        self.progress.setRange(0, 0)
        self.progress.show()
        self.cancel_button.setText("Cancel export")
        self.cancel_button.show()
        self.statusBar().showMessage("Exporting corrected images…")
        self.update_controls()
        self.export_worker.start()

    def export_progress(self, done, total, filename):
        self.progress.setRange(0, total)
        self.progress.setValue(done)
        self.statusBar().showMessage(f"Exporting {done}/{total}: {filename}")

    def export_complete(self, result):
        self.export_outcome = f"Exported {result.count} frames to {self.export_worker.destination}"

    def export_error(self, message):
        self.export_outcome = "Image export failed"
        self.show_error(message)

    def export_finished(self):
        worker = self.export_worker
        self.export_worker = None
        worker.deleteLater()
        self.progress.hide()
        self.cancel_button.hide()
        self.statusBar().showMessage(self.export_outcome or
                                    ("Export cancelled" if worker.cancel.is_set() else "Export finished"))
        self.update_controls()

    def render_images(self):
        if not self.ensure_analysis("render"):
            return
        source_size = next((tuple(size) for size in self.sequence.sizes if size[0] and size[1]), None)
        dialog = VideoRenderDialog(self.sequence.folder, self.sequence.video_settings, self,
                                   frame_count=len(self.sequence.frames), source_size=source_size)
        if dialog.exec():
            self.start_video_render(dialog.destination(), dialog.settings())
            self.update_music_label()

    def start_video_render(self, destination, settings=None):
        self.stop_playback()
        if not self.sequence or not self.sequence.analysis or self.import_worker or self.analysis_worker or self.export_worker or self.video_worker:
            return
        settings = settings or self.sequence.video_settings
        self.sequence.video_settings = VideoSettings.from_dict(settings.to_dict())
        chosen = self.sequence.video_settings.to_dict()
        self.store("defaults/video", json.dumps({key: chosen[key] for key in _VIDEO_DEFAULT_KEYS}))
        self.dirty = True
        self.video_outcome = None
        self.statusBar().setToolTip("")
        self.video_worker = VideoWorker(self.sequence, destination, self.sequence.video_settings)
        self.video_worker.progress.connect(self.video_progress)
        self.video_worker.result.connect(self.video_complete)
        self.video_worker.error.connect(self.video_error)
        self.video_worker.finished.connect(self.video_finished)
        self.progress.setRange(0, 0)
        self.progress.show()
        self.cancel_button.setText("Cancel render")
        self.cancel_button.show()
        self.statusBar().showMessage("Preparing video render…")
        self.update_controls()
        self.video_worker.start()

    def video_progress(self, done, total, message):
        self.progress.setRange(0, total)
        self.progress.setValue(done)
        self.statusBar().showMessage(f"Video {done}/{total}: {message}")

    def video_complete(self, result):
        self.video_outcome = f"Rendered {result.frame_count} frames with {result.encoder} to {result.path}"
        details = self.video_outcome
        if result.warnings:
            details += "\n\n" + "\n\n".join(result.warnings)
            fallback = any("fall" in warning.lower() for warning in result.warnings)
            cpu = result.encoder in {"libx264", "libx265"}
            summary = (("CPU fallback" if cpu else f"fallback to {result.encoder}") if fallback
                       else f"{len(result.warnings)} render warning(s)")
            self.video_outcome += f" | {summary}; details in tooltip"
            for warning in result.warnings:
                log.warning("Video render warning: %s", warning)
        self.statusBar().setToolTip(details)

    def video_error(self, message):
        self.video_outcome = "Video render failed"
        self.statusBar().setToolTip("")
        self.show_error(message)

    def video_finished(self):
        worker = self.video_worker
        self.video_worker = None
        worker.deleteLater()
        self.progress.hide()
        self.cancel_button.hide()
        if self.video_outcome is None:
            self.statusBar().setToolTip("")
        self.statusBar().showMessage(self.video_outcome or
                                    ("Video render cancelled" if worker.cancel.is_set() else "Video render finished"))
        self.update_controls()

    def update_analysis_info(self):
        analysis = self.sequence.analysis if self.sequence else None
        if not analysis:
            self.analysis_info.setText("No analysis yet")
            self.analysis_info.setToolTip("")
            self.deflicker.ev_label.setText("Analyze to calculate correction")
            return
        frame = analysis.frames[self.current]
        ev = self.corrections[self.current] if self.corrections else None
        self.deflicker.ev_label.setText("Correction unavailable for this frame" if ev is None else
                                       f"Frame correction: {ev:+.3f} EV")
        errors = [f"Frame {i + 1}: {f.error}" for i, f in enumerate(analysis.frames) if f.error]
        unreliable = sum(not f.error and (f.dark_fraction > 0.5 or f.clipped_fraction > 0.05)
                         for f in analysis.frames)
        details = (f"Frame unavailable: {frame.error}" if frame.error else
            f"Linear luminance: {frame.brightness:.6g} | Target: {analysis.target[self.current]:.6g} | "
            f"Median: {frame.median:.6g} | P10/P90: {frame.p10:.6g}/{frame.p90:.6g}")
        self.analysis_info.setText(f"{details}\n{len(errors)} failed frames (gaps retained); "
            f"{unreliable} mostly black / clipped frames. Global analysis can be unreliable for scene changes.")
        self.analysis_info.setToolTip("\n".join(errors))

    def navigate(self, index):
        self.stop_playback()
        if not self.sequence or not 0 <= index < len(self.sequence.frames):
            return
        # Browsing is not an edit: the frame position is saved with the project
        # but changing it alone never prompts to save.
        self.current = index
        self.slider.blockSignals(True)
        self.slider.setValue(index)
        self.slider.blockSignals(False)
        self.browser.blockSignals(True)
        self.browser.setCurrentRow(index)
        self.browser.blockSignals(False)
        self.frame_label.setText(self.frame_text(index))
        self.chart.set_current(index)
        self.frame_table.set_current(index)
        self.update_playhead(index)
        self.update_analysis_info()
        self.request_preview()
        self.update_controls()

    def request_preview(self):
        self.stop_playback()
        self.preview_token += 1
        if not self.sequence:
            self.pending_preview = None
            return
        ev, signature, raw_key = None, None, None
        if self.deflicker.corrected():
            ev = self.corrections[self.current] if self.corrections else None
            if ev is None:
                self.pending_preview = None
                self.viewer.message("Correction unavailable. Analyze a readable frame first.")
                return
            signature = self.sequence.analysis.signatures[self.current]
            raw_key = self.sequence.analysis.raw_settings_key
        path = self.sequence.frames[self.current]
        quick = ev is not None and self.slider.isSliderDown()
        if Path(path).suffix.lower() not in RAW_EXTENSIONS:
            self.preview_source.clear()
        elif ev is None:
            self.preview_source.setText("Original: camera-embedded JPEG preview when available "
                                        "(camera rendering, not the RAW development used for export)")
        elif quick:
            self.preview_source.setText("Scrubbing: correction applied to the cached preview; "
                                        "release the slider for the RAW development")
        else:
            self.preview_source.setText("Corrected: developed from RAW with the current RAW settings")
        # While scrubbing, even the original stays the light cached preview.
        full = self.viewer.zoom is not None and not self.slider.isSliderDown()
        self.pending_preview = (self.preview_token, path, ev, signature, raw_key, quick, full)
        if self.viewer.image.isNull():
            # Keep the previous frame on screen while the next one loads.
            self.viewer.message("Loading corrected preview…" if ev is not None else "Loading original preview…")
        self.start_preview()

    def source_width(self, index):
        """Width of the full-resolution frame, so the viewer's 100% means source pixels."""
        sizes = self.sequence.sizes if self.sequence else []
        return sizes[index][0] if 0 <= index < len(sizes) else 0

    def viewer_needs_detail(self):
        # The viewer zoomed in on a reduced preview: fetch the whole frame.
        if self.sequence and not self.playback.playing and not self.slider.isSliderDown():
            self.request_preview()

    def slider_released(self):
        # Replace the quick scrubbing preview with the full-precision one.
        if self.sequence and (self.deflicker.corrected() or self.viewer.zoom is not None):
            self.request_preview()

    def start_preview(self):
        if self.preview_worker or self.pending_preview is None:
            return
        token, path, ev, signature, raw_key, quick, full = self.pending_preview
        self.pending_preview = None
        self.preview_worker = PreviewWorker(token, path, self.cache, ev, signature, raw_key, quick, full)
        self.preview_worker.result.connect(self.preview_complete)
        self.preview_worker.finished.connect(self.preview_finished)
        self.preview_worker.start()

    def preview_complete(self, token, image, error):
        if self.sequence and token == self.preview_token and self.pending_preview is None:
            if error:
                self.viewer.message(f"Frame unavailable\n{error}")
            else:
                self.viewer.show_image(image, self.source_width(self.current))

    def preview_finished(self):
        self.preview_worker.deleteLater()
        self.preview_worker = None
        self.start_preview()

    def stop_playback(self):
        """Stop without returning to the last played frame (a user action takes over)."""
        if self.playback.playing:
            self.playback.stop(emit=False)
            self.update_controls()

    def toggle_playback(self):
        if self.playback.playing:
            self.playback.stop()
            return
        if not self.sequence or not self.play_button.isEnabled():
            return
        frames, cache = list(self.sequence.frames), self.cache
        start = self.current if self.current < len(frames) - 1 else 0
        corrections = None
        if self.deflicker.corrected() and self.corrections:
            corrections = list(self.corrections)

        def preview_path(index):
            # Runs on the loader thread; previews were cached during import.
            try:
                path = cache.path(Path(frames[index]))
            except OSError:
                return None
            return path if path.exists() else None

        # Playback shows the video framing: the cropped picture only.
        self.sync_crop(editing=False)
        settings = self.sequence.video_settings
        size = (max(64, self.viewer.width()), max(64, self.viewer.height()))
        self.preview_token += 1
        self.pending_preview = None
        self.preview_source.setText(
            ("Playback (corrected): exposure correction applied to cached previews" if corrections else
             "Playback (original): cached previews") + f" at {settings.fps} FPS; final quality is in Render Video")
        self.playback.start(preview_path, len(frames), start, settings.fps, size, corrections,
                            settings.audio_path, settings.audio_start, settings.audio_fade_in,
                            settings.audio_fade_out)
        self.update_controls()

    def show_playback_frame(self, index, image):
        if not self.sequence or index >= len(self.sequence.frames):
            return
        if image is None:
            self.viewer.message(f"Frame {index + 1} preview unavailable")
        else:
            self.viewer.show_image(image, self.source_width(index))
        self.slider.blockSignals(True)
        self.slider.setValue(index)
        self.slider.blockSignals(False)
        self.frame_label.setText(self.frame_text(index))
        self.chart.set_current(index)
        self.update_playhead(index)

    def playback_finished(self, index):
        self.update_controls()
        if self.sequence:
            self.navigate(index)

    # Crop ---------------------------------------------------------------------
    def frame_size(self):
        """(width, height) of the first readable frame, or None."""
        sizes = self.sequence.sizes if self.sequence else []
        return next((tuple(size) for size in sizes if size[0] and size[1]), None)

    def sync_crop(self, editing=None):
        """Show the sequence's crop in the viewer and the crop controls."""
        settings = self.sequence.video_settings if self.sequence else None
        rect = settings.crop_rect if settings else None
        self.crop_shape.blockSignals(True)
        self.crop_shape.setCurrentIndex(max(0, self.crop_shape.findData(settings.crop_aspect if rect else "")))
        self.crop_shape.blockSignals(False)
        # The crop's own shape, so a crop keeps its proportions on any frame size.
        ratio = rect[2] / rect[3] if rect else None
        self.viewer.set_crop(rect, ratio, self.viewer.crop_editing if editing is None else editing)
        self.crop_button.blockSignals(True)
        self.crop_button.setChecked(self.viewer.crop_editing)
        self.crop_button.blockSignals(False)
        self.crop_button.setText("Done" if self.viewer.crop_editing else "Edit crop")
        self.update_crop_status()
        self.update_controls()

    def update_crop_status(self):
        settings = self.sequence.video_settings if self.sequence else None
        size = self.frame_size()
        if not settings or settings.crop_rect is None or not size:
            self.crop_button.setToolTip("Edit: show the whole frame with the crop on top.\n"
                                        "Done: show only the cropped picture, as in the rendered video.")
            return
        left, top, right, bottom = crop_box(size, settings.crop_rect)
        message = f"Crop {settings.crop_aspect}: {right - left} × {bottom - top} px of the source frame"
        self.crop_button.setToolTip(message)
        self.statusBar().showMessage(message, 6000)

    def crop_shape_changed(self):
        if not self.sequence:
            return
        name = self.crop_shape.currentData()
        settings = self.sequence.video_settings
        self.stop_playback()
        if not name:
            self.sequence.video_settings = replace(settings, crop_rect=None, crop_aspect="")
            editing = False
        else:
            size = self.frame_size() or (3, 2)
            rect = reshape_crop(settings.crop_rect, normalized_ratio(aspect_ratio(name, size), size))
            self.sequence.video_settings = replace(settings, crop_rect=rect, crop_aspect=name)
            editing = True  # A new shape is placed for the user to adjust.
        self.dirty = True
        self.sync_crop(editing=editing)

    def crop_edit_toggled(self, checked):
        self.stop_playback()
        self.sync_crop(editing=checked)

    def crop_edited(self, rect):
        if not self.sequence:
            return
        self.sequence.video_settings = replace(self.sequence.video_settings, crop_rect=rect)
        self.dirty = True
        self.update_crop_status()

    def import_music(self):
        if not self.sequence:
            return
        pattern = " ".join("*" + extension for extension in sorted(AUDIO_EXTENSIONS))
        filename, _ = QFileDialog.getOpenFileName(self, "Import music", str(Path(self.sequence.folder).parent),
                                                  f"Audio ({pattern})")
        if filename:
            self.set_music(filename)

    def set_music(self, filename):
        try:
            # A different song starts from its beginning.
            settings = replace(self.sequence.video_settings, audio_start=0.0,
                               audio_path=str(Path(filename).resolve()) if filename else "")
        except ValueError as error:
            self.show_error(str(error))
            return
        self.stop_playback()
        self.sequence.video_settings = settings
        self.dirty = True
        self.update_music_label()
        if filename:
            self.tabs.setCurrentIndex(self.tabs.count() - 1)  # Show the new song's waveform.

    def update_music_label(self):
        if not self.sequence:
            self.music_label.clear()
            self.refresh_soundtrack()
            return
        settings = self.sequence.video_settings
        self.speed.blockSignals(True)
        self.speed.setValue(settings.fps)
        self.speed.blockSignals(False)
        music = Path(settings.audio_path).name if settings.audio_path else "no music"
        self.music_label.setText(f"Music: {music}")
        self.music_label.setToolTip(settings.audio_path)
        self.frame_label.setText(self.frame_text(self.current))
        self.refresh_soundtrack()

    def build_music_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        row = QHBoxLayout()
        self.music_name = QLabel("No music")
        row.addWidget(self.music_name, 1)
        self.music_fade_in = QDoubleSpinBox()
        self.music_fade_out = QDoubleSpinBox()
        for title, control in (("Fade in", self.music_fade_in), ("Fade out", self.music_fade_out)):
            control.setRange(0, MAX_AUDIO_FADE)
            control.setSingleStep(0.5)
            control.setDecimals(1)
            control.setSuffix(" s")
            edge = "start" if control is self.music_fade_in else "end"
            control.setToolTip(f"{title} length at the {edge} of the video; 0 = no fade")
            control.valueChanged.connect(self.music_fades_changed)
            row.addWidget(QLabel(title))
            row.addWidget(control)
        self.music_import_button = QPushButton("Import Music…")
        self.music_import_button.clicked.connect(self.import_music)
        self.music_remove_button = QPushButton("Remove")
        self.music_remove_button.clicked.connect(lambda: self.set_music(""))
        row.addWidget(self.music_import_button)
        row.addWidget(self.music_remove_button)
        layout.addLayout(row)
        self.soundtrack = SoundtrackWidget()
        self.soundtrack.start_changed.connect(self.music_start_changed)
        layout.addWidget(self.soundtrack, 1)
        hint = QLabel("Drag the highlighted part of the song (or click the waveform) to choose where the "
                      "music starts; its length equals the video at the current speed. Yellow line: volume.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.waveform_worker = None
        self.waveform_path = None
        self.pending_waveform = None
        return tab

    def refresh_soundtrack(self):
        settings = self.sequence.video_settings if self.sequence else None
        path = settings.audio_path if settings else ""
        for control, value in ((self.music_fade_in, settings.audio_fade_in if settings else 0),
                               (self.music_fade_out, settings.audio_fade_out if settings else 0)):
            control.blockSignals(True)
            control.setValue(value)
            control.blockSignals(False)
            control.setEnabled(bool(path))
        self.music_remove_button.setEnabled(bool(path))
        self.music_import_button.setEnabled(bool(settings))
        self.music_name.setText(Path(path).name if path else "No music")
        if not settings:
            self.waveform_path = None
            self.soundtrack.set_waveform(None, "Import images, then music")
            return
        self.soundtrack.set_region(settings.audio_start, len(self.sequence.frames) / settings.fps,
                                   settings.audio_fade_in, settings.audio_fade_out)
        if path != self.waveform_path:
            self.waveform_path = path
            if not path:
                self.soundtrack.set_waveform(None, "Import music to show its waveform")
            else:
                self.soundtrack.set_waveform(None, "Reading waveform…")
                self.start_waveform(settings.ffmpeg_path, path)
        self.update_playhead(self.current)

    def start_waveform(self, ffmpeg_path, path):
        if self.waveform_worker is not None:
            # Its late result is ignored; the newest request starts when it ends.
            self.waveform_worker.cancel.set()
            self.pending_waveform = (ffmpeg_path, path)
            return
        self.pending_waveform = None
        self.waveform_worker = WaveformWorker(ffmpeg_path, path)
        self.waveform_worker.result.connect(self.waveform_ready)
        self.waveform_worker.finished.connect(self.waveform_finished)
        self.waveform_worker.start()

    def waveform_ready(self, path, waveform, error):
        if path != self.waveform_path:
            return
        if error:
            self.statusBar().showMessage(f"Music waveform unavailable: {error}", 15000)
        self.soundtrack.set_waveform(waveform, error)

    def waveform_finished(self):
        worker, self.waveform_worker = self.waveform_worker, None
        worker.deleteLater()
        if self.pending_waveform:
            self.start_waveform(*self.pending_waveform)

    def update_playhead(self, index):
        settings = self.sequence.video_settings if self.sequence else None
        self.soundtrack.set_playhead(settings.audio_start + index / settings.fps
                                     if settings and settings.audio_path else None)

    def music_start_changed(self, start):
        if not self.sequence:
            return
        self.stop_playback()
        self.sequence.video_settings = replace(self.sequence.video_settings, audio_start=start)
        self.dirty = True
        self.update_playhead(self.current)

    def music_fades_changed(self):
        if not self.sequence:
            return
        self.stop_playback()
        self.sequence.video_settings = replace(self.sequence.video_settings,
            audio_fade_in=self.music_fade_in.value(), audio_fade_out=self.music_fade_out.value())
        self.dirty = True
        self.refresh_soundtrack()

    @staticmethod
    def format_time(seconds):
        return f"{int(seconds // 60)}:{seconds % 60:04.1f}"

    def frame_text(self, index):
        """Frame position plus its time in the video at the current speed."""
        if not self.sequence:
            return "0 / 0"
        count, fps = len(self.sequence.frames), self.sequence.video_settings.fps
        return (f"{index + 1} / {count}   {self.format_time(index / fps)} / "
                f"{self.format_time(count / fps)}")

    def speed_changed(self, fps):
        if not self.sequence or fps == self.sequence.video_settings.fps:
            return
        self.sequence.video_settings = replace(self.sequence.video_settings, fps=fps)
        self.dirty = True
        self.playback.change_fps(fps)
        index = self.playback.last_index if self.playback.playing else self.current
        self.frame_label.setText(self.frame_text(index))
        self.refresh_soundtrack()  # The music region always spans the video length.
        self.statusBar().showMessage(
            f"Speed {fps} FPS: video length {self.format_time(len(self.sequence.frames) / fps)}")

    def save(self):
        if not self.sequence:
            return False
        path = self.project_path
        if path is None:
            filename, _ = QFileDialog.getSaveFileName(
                self, "Save project", str(Path(self.stored_folder("folders/project")) / "Untitled.astrolapse"),
                "AstroLapse project (*.astrolapse)")
            if not filename:
                return False
            path = Path(filename)
            self.store("folders/project", str(path.parent))
            if path.suffix.lower() != ".astrolapse":
                path = path.with_suffix(".astrolapse")
                if path.exists() and QMessageBox.question(self, "Replace project?",
                    f"Replace {path.name}?", QMessageBox.StandardButton.Yes |
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                    return False
        try:
            save_project(path, self.sequence, self.current)
            self.project_path, self.dirty = path, False
            self.statusBar().showMessage(f"Saved {path.name}")
            return True
        except Exception as error:
            log.exception("Save failed")
            self.show_error(str(error))
            return False

    def open_project(self):
        filename, _ = QFileDialog.getOpenFileName(self, "Open project", self.stored_folder("folders/project"),
                                                 "AstroLapse project (*.astrolapse)")
        if filename and self.confirm_discard():
            try:
                path = Path(filename)
                self.store("folders/project", str(path.parent))
                sequence, current = load_project(path)
                self.start_import(Path(sequence.folder), sequence.frames, current, path,
                                  sequence.analysis, sequence.smoothing_window, sequence.warnings,
                                  sequence.deflicker_settings, sequence.export_settings, sequence.video_settings,
                                  sequence.raw_settings)
            except Exception as error:
                log.exception("Open failed")
                self.show_error(str(error))

    def show_error(self, message):
        QMessageBox.critical(self, "AstroLapse", message)

    def closeEvent(self, event):
        self.stop_playback()
        if self.import_worker or self.analysis_worker or self.export_worker or self.video_worker:
            self.cancel_import()
            self.statusBar().showMessage("Background work is stopping. Close again after it finishes.")
            event.ignore()
            return
        if self.preview_worker:
            self.pending_preview = None
            self.preview_token += 1
            self.statusBar().showMessage("Preview is stopping. Close again after it finishes.")
            event.ignore()
            return
        if not self.confirm_discard():
            event.ignore()
            return
        self.pending_preview = None
        if self.waveform_worker is not None:
            # Waveform decoding polls its cancel flag every 0.1 s.
            self.pending_waveform = None
            self.waveform_worker.cancel.set()
            self.waveform_worker.wait(5000)
        self.store("window/geometry", self.saveGeometry())
        self.store("window/splitter", self.splitter.saveState())
        event.accept()


def run():
    set_windows_app_id()  # Before any window exists, so the taskbar uses our icon.
    app = QApplication(sys.argv)
    app.setOrganizationName("AstroLapse")
    app.setApplicationName("AstroLapse")
    apply_app_icon(app)
    logs = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
    logs.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=logs / "astrolapse.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    window = MainWindow(settings=QSettings())
    window.show()
    sys.exit(app.exec())
