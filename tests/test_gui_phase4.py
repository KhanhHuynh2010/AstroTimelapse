import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
from threading import Event, get_ident
from types import SimpleNamespace
import time

from PIL import Image
import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialogButtonBox

from astrolapse.core.sequence_manager import Cancelled
from astrolapse.export.video_encoder import VideoSettings
from astrolapse.gui.main_window import MainWindow
from astrolapse.gui.video_dialog import VideoRenderDialog


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def wait_until(app, condition):
    deadline = time.monotonic() + 15
    while not condition():
        app.processEvents()
        if time.monotonic() > deadline:
            raise AssertionError("Video GUI worker timed out")
        time.sleep(0.005)
    app.processEvents()


def make_window(app, tmp_path):
    source = tmp_path / "photos"
    source.mkdir()
    for index in range(3):
        Image.new("RGB", (64, 32), (70 + index, 70, 70)).save(source / f"frame{index}.png")
    window = MainWindow(tmp_path / "cache")
    window.show()
    assert not window.render_action.isEnabled()
    window.start_import(source)
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    assert window.render_action.isEnabled()  # Analyzes first when clicked.
    window.start_analysis()
    wait_until(app, lambda: window.analysis_worker is None and window.preview_worker is None)
    assert window.render_action.isEnabled()
    return window


def test_background_video_render_settings_progress_and_result(app, tmp_path, monkeypatch):
    window = make_window(app, tmp_path)
    settings = VideoSettings(resolution="4k", fps=25, hardware="cpu", quality=18, fit="crop")
    captured, errors, ticks = [], [], []
    warning = "NVENC unavailable; CPU fallback\n" + "Long encoder diagnostic\n" * 300
    gui_thread = get_ident()
    timer = QTimer()
    timer.setInterval(1)
    timer.timeout.connect(lambda: ticks.append(1))

    def render(paths, analysis, deflicker, output, passed_settings, cancel, progress):
        assert get_ident() != gui_thread
        captured.append((list(paths), passed_settings))
        progress(1, 3, "Encoding libx264")
        time.sleep(0.04)
        return SimpleNamespace(path=str(output), encoder="libx264", frame_count=3,
                               warnings=[warning])

    monkeypatch.setattr("astrolapse.gui.main_window.render_video", render)
    monkeypatch.setattr(window, "show_error", errors.append)
    timer.start()
    window.statusBar().setToolTip("Previous render details")
    window.start_video_render(tmp_path / "out.mp4", settings)
    assert window.statusBar().toolTip() == ""
    assert not window.render_action.isEnabled()
    assert not window.export_action.isEnabled()
    assert not window.deflicker.controls.isEnabled()
    assert not window.deflicker.analyze_button.isEnabled()
    assert window.slider.isEnabled()
    wait_until(app, lambda: window.video_worker is None)
    timer.stop()
    assert ticks and not errors
    assert captured == [(window.sequence.frames, settings)]
    assert window.sequence.video_settings == settings
    assert window.render_action.isEnabled()
    assert "libx264" in window.statusBar().currentMessage()
    assert "CPU fallback" in window.statusBar().currentMessage()
    assert "\n" not in window.statusBar().currentMessage()
    assert len(window.statusBar().currentMessage()) < 350
    assert warning in window.statusBar().toolTip()
    window.dirty = False
    window.close()


def test_video_cancel_close_and_error_unlock_controls(app, tmp_path, monkeypatch):
    window = make_window(app, tmp_path)
    entered, release = Event(), Event()
    errors = []

    def render(paths, analysis, deflicker, output, settings, cancel, progress):
        entered.set()
        if not release.wait(5):
            raise RuntimeError("Video test gate timed out")
        if cancel.is_set():
            raise Cancelled()
        raise AssertionError("Expected cancellation")

    monkeypatch.setattr("astrolapse.gui.main_window.render_video", render)
    monkeypatch.setattr(window, "show_error", errors.append)
    try:
        window.start_video_render(tmp_path / "out.mp4")
        wait_until(app, entered.is_set)
        assert not window.close()
        assert window.video_worker.cancel.is_set()
        assert window.isVisible()
    finally:
        release.set()
    wait_until(app, lambda: window.video_worker is None)
    assert window.statusBar().currentMessage() == "Video render cancelled"
    assert window.statusBar().toolTip() == ""
    assert not errors and window.render_action.isEnabled()

    def fail(*args):
        raise ValueError("FFmpeg missing: configure the executable path")

    monkeypatch.setattr("astrolapse.gui.main_window.render_video", fail)
    window.statusBar().setToolTip("Previous success details")
    window.start_video_render(tmp_path / "out.mp4")
    wait_until(app, lambda: window.video_worker is None)
    assert errors == ["FFmpeg missing: configure the executable path"]
    assert window.statusBar().currentMessage() == "Video render failed"
    assert window.statusBar().toolTip() == ""
    assert window.render_action.isEnabled()
    window.dirty = False
    window.close()


def test_video_settings_restore_and_dialog_fields(app, tmp_path):
    window = make_window(app, tmp_path)
    settings = VideoSettings(resolution="4k", fps=60, codec="h265", hardware="nvenc",
                             quality=24, fit="crop", ffmpeg_path="C:/Tools/ffmpeg.exe")
    window.start_import(Path(window.sequence.folder), window.sequence.frames,
                         analysis=window.sequence.analysis, video_settings=settings)
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    assert window.sequence.video_settings == settings
    dialog = VideoRenderDialog(window.sequence.folder, settings, window)
    assert dialog.settings() == settings
    assert dialog.destination().suffix == ".mp4"
    assert dialog.resolution.currentText().startswith("4K")
    dialog.reject()
    window.dirty = False
    window.close()


def test_encoder_detection_is_background_and_cancellation_is_safe(app, tmp_path, monkeypatch):
    dialog = VideoRenderDialog(tmp_path, VideoSettings())
    dialog.show()
    entered, release = Event(), Event()
    gui_thread = get_ident()

    def detect(path, cancel):
        assert get_ident() != gui_thread
        entered.set()
        if not release.wait(5):
            raise RuntimeError("Detection test gate timed out")
        if cancel.is_set():
            raise Cancelled()
        return SimpleNamespace(ffmpeg_path="C:/Tools/ffmpeg.exe", encoders=["libx264", "h264_nvenc"])

    monkeypatch.setattr("astrolapse.gui.video_dialog.detect_capabilities", detect)
    try:
        dialog.detect_encoders()
        wait_until(app, entered.is_set)
        assert not dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled()
        assert not dialog.close()
        assert dialog.detection_worker.cancel.is_set()
        assert dialog.isVisible()
    finally:
        release.set()
    wait_until(app, lambda: dialog.detection_worker is None)
    assert "cancelled" in dialog.capabilities.text()
    assert dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled()
    dialog.detect_encoders()
    wait_until(app, lambda: dialog.detection_worker is None)
    assert "libx264" in dialog.capabilities.text()
    assert "does not guarantee" in dialog.capabilities.text()
    assert dialog.close()


def test_video_dialog_refuses_existing_destination(app, tmp_path, monkeypatch):
    dialog = VideoRenderDialog(tmp_path, VideoSettings())
    existing = tmp_path / "existing.mp4"
    existing.write_bytes(b"keep me")
    dialog.output.setText(str(existing))
    messages = []
    monkeypatch.setattr("astrolapse.gui.video_dialog.QMessageBox.warning", lambda *args: messages.append(args))
    dialog.accept()
    assert dialog.result() == 0
    assert messages and existing.read_bytes() == b"keep me"
    dialog.output.setText(str(tmp_path / "new.mp4"))
    dialog.accept()
    assert dialog.result() == 1


def test_encoder_summary_stays_compact_for_large_capability_list(app, tmp_path):
    dialog = VideoRenderDialog(tmp_path, VideoSettings())
    encoders = [f"unrelated_encoder_{index}" for index in range(300)]
    encoders.extend(["libx264", "libx265", "h264_nvenc", "hevc_nvenc"])
    dialog.detection_complete(SimpleNamespace(ffmpeg_path="C:/Tools/ffmpeg.exe", encoders=encoders))
    text = dialog.capabilities.text()
    assert "Available supported encoders" in text
    assert all(name in text for name in ("libx264", "libx265", "h264_nvenc", "hevc_nvenc"))
    assert "unrelated_encoder" not in text
    assert len(text) < 300
    dialog.reject()
