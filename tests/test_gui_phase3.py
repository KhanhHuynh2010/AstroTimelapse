import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
from threading import Event
import time

from PIL import Image
import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
import tifffile

from astrolapse.core.sequence_manager import Cancelled
from astrolapse.core.deflicker_engine import DeflickerSettings
from astrolapse.export.image_exporter import ExportSettings
from astrolapse.gui.main_window import MainWindow


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def wait_until(app, condition):
    deadline = time.monotonic() + 20
    while not condition():
        app.processEvents()
        if time.monotonic() > deadline:
            raise AssertionError("Background GUI operation timed out")
        time.sleep(0.005)
    app.processEvents()


def make_window(app, tmp_path, count=31):
    source = tmp_path / "photos"
    source.mkdir()
    for index in range(count):
        value = 45 if index % 2 else 90
        Image.new("RGB", (80, 40), (value, value, value)).save(source / f"frame{index:03}.png")
    window = MainWindow(tmp_path / "cache")
    window.show()
    window.start_import(source)
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    window.start_analysis()
    wait_until(app, lambda: window.analysis_worker is None and window.preview_worker is None)
    window.navigate(15)
    wait_until(app, lambda: window.preview_worker is None)
    return window


def test_before_after_strength_disable_and_settings_restore(app, tmp_path):
    window = make_window(app, tmp_path)
    assert window.export_action.isEnabled()
    assert window.corrections[15] > 0
    original = window.viewer.image.toImage().pixelColor(0, 0).red()
    window.deflicker.mode.setCurrentIndex(1)
    wait_until(app, lambda: window.preview_worker is None)
    corrected = window.viewer.image.toImage().pixelColor(0, 0).red()
    assert corrected > original
    assert window.chart.corrected[15] > window.sequence.analysis.frames[15].brightness
    window.deflicker.strength.setValue(0)
    wait_until(app, lambda: window.preview_worker is None)
    assert window.corrections == [0] * 31
    assert window.viewer.image.toImage().pixelColor(0, 0).red() == 45
    window.deflicker.reset.click()
    wait_until(app, lambda: window.preview_worker is None)
    assert window.corrections[15] > 0
    window.deflicker.enabled.setChecked(False)
    wait_until(app, lambda: window.preview_worker is None)
    assert window.corrections == [0] * 31
    settings = DeflickerSettings(enabled=True, strength=0.5, ev_limit=1.25)
    window.dirty = False
    window.start_import(Path(window.sequence.folder), window.sequence.frames,
        analysis=window.sequence.analysis, deflicker_settings=settings,
        export_settings=ExportSettings(format="jpeg", bit_depth=8, jpeg_quality=92))
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    assert window.deflicker.strength.value() == 50
    assert window.deflicker.ev_limit.value() == 1.25
    assert window.sequence.export_settings.jpeg_quality == 92
    window.dirty = False
    window.close()


def test_stale_corrected_preview_cannot_replace_original(app, tmp_path, monkeypatch):
    window = make_window(app, tmp_path)
    entered, release = Event(), Event()

    def delayed_preview(*args):
        entered.set()
        if not release.wait(5):
            raise RuntimeError("Preview test gate timed out")
        return Image.new("RGB", (80, 40), (210, 210, 210))

    monkeypatch.setattr("astrolapse.gui.main_window.load_corrected_preview", delayed_preview)
    try:
        window.deflicker.mode.setCurrentIndex(1)
        wait_until(app, entered.is_set)
        window.deflicker.mode.setCurrentIndex(0)
    finally:
        release.set()
    wait_until(app, lambda: window.preview_worker is None)
    assert window.viewer.image.toImage().pixelColor(0, 0).red() == 45
    window.dirty = False
    window.close()


def test_background_export_and_error_reporting(app, tmp_path, monkeypatch):
    window = make_window(app, tmp_path)
    ticks = []
    timer = QTimer()
    timer.setInterval(1)
    timer.timeout.connect(lambda: ticks.append(1))
    timer.start()
    destination = tmp_path / "corrected"
    errors = []
    monkeypatch.setattr(window, "show_error", errors.append)
    window.start_export(destination)
    assert not window.analyze_action.isEnabled()
    assert not window.deflicker.controls.isEnabled()
    assert not window.deflicker.analyze_button.isEnabled()
    wait_until(app, lambda: window.export_worker is None)
    timer.stop()
    assert ticks
    assert not errors
    assert len(list(destination.glob("*.tif"))) == 31
    assert tifffile.imread(destination / "frame000001.tif").shape == (40, 80, 3)
    assert "Exported 31" in window.statusBar().currentMessage()
    assert window.export_action.isEnabled()
    window.start_export(destination)
    wait_until(app, lambda: window.export_worker is None)
    assert errors and "already exists" in errors[-1]
    assert window.statusBar().currentMessage() == "Image export failed"
    window.dirty = False
    window.close()


def test_cancel_export_unlocks_controls(app, tmp_path, monkeypatch):
    window = make_window(app, tmp_path)
    entered, release = Event(), Event()

    def blocked_export(paths, analysis, deflicker, output, settings, cancel, progress):
        entered.set()
        if not release.wait(5):
            raise RuntimeError("Export test gate timed out")
        if cancel.is_set():
            raise Cancelled()
        raise AssertionError("Expected cancellation")

    monkeypatch.setattr("astrolapse.gui.main_window.export_sequence", blocked_export)
    try:
        window.start_export(tmp_path / "cancelled")
        wait_until(app, entered.is_set)
        window.cancel_button.click()
    finally:
        release.set()
    wait_until(app, lambda: window.export_worker is None)
    assert window.statusBar().currentMessage() == "Export cancelled"
    assert window.deflicker.controls.isEnabled() and window.analyze_action.isEnabled()
    assert window.deflicker.analyze_button.isEnabled()
    assert not (tmp_path / "cancelled").exists()
    window.dirty = False
    window.close()


def test_close_waits_for_preview_without_blocking_gui(app, tmp_path, monkeypatch):
    window = make_window(app, tmp_path)
    entered, release = Event(), Event()

    def delayed_preview(*args):
        entered.set()
        if not release.wait(5):
            raise RuntimeError("Close-preview test gate timed out")
        return Image.new("RGB", (80, 40))

    monkeypatch.setattr("astrolapse.gui.main_window.load_corrected_preview", delayed_preview)
    try:
        window.deflicker.mode.setCurrentIndex(1)
        wait_until(app, entered.is_set)
        assert not window.close()
        assert window.isVisible()
        assert window.preview_worker is not None
        assert "Preview is stopping" in window.statusBar().currentMessage()
        assert not release.is_set()
    finally:
        release.set()
    wait_until(app, lambda: window.preview_worker is None)
    window.dirty = False
    assert window.close()
