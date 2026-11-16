"""Parallel import, quick scrubbing preview, cached chart and remembered settings."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
from pathlib import Path
from threading import Event
import time

from PIL import Image
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from astrolapse.core.sequence_manager import Cancelled, PreviewCache, scan
from astrolapse.export.image_exporter import ExportSettings
from astrolapse.export.video_encoder import VideoSettings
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


def _frames(folder, count=24):
    folder.mkdir()
    for index in range(count):
        value = 45 if index % 2 else 90
        Image.new("RGB", (80 + index, 40), (value, value, value)).save(folder / f"frame{index:03}.png")
    return folder


def test_parallel_scan_keeps_frame_order_and_reports_bad_files_in_place(tmp_path):
    source = _frames(tmp_path / "photos")
    (source / "frame010.png").write_bytes(b"not an image")
    calls = []
    sequence = scan(source, PreviewCache(tmp_path / "cache"), Event(),
                    lambda done, total, thumb: calls.append((done, total, thumb)))
    assert [Path(frame).name for frame in sequence.frames] == [f"frame{i:03}.png" for i in range(24)]
    assert [done for done, _, _ in calls] == list(range(1, 25)) and {total for _, total, _ in calls} == {24}
    # Each frame has its own width, so sizes prove results were not reordered.
    assert sequence.sizes == [(0, 0) if i == 10 else (80 + i, 40) for i in range(24)]
    assert calls[10][2] == "" and all(Path(thumb).is_file() for i, (_, _, thumb) in enumerate(calls) if i != 10)
    assert any(warning.startswith("frame010.png:") for warning in sequence.warnings)
    assert len(sequence.metadata) == 24


def test_parallel_scan_cancel_raises_and_stops(tmp_path):
    source = _frames(tmp_path / "photos")
    cancel = Event()

    def progress(done, total, thumb):
        if done == 3:
            cancel.set()

    with pytest.raises(Cancelled):
        scan(source, PreviewCache(tmp_path / "cache"), cancel, progress)


def _window(app, tmp_path, settings=None):
    window = MainWindow(tmp_path / "cache", settings=settings)
    window.show()
    window.start_import(_frames(tmp_path / "photos"))
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    return window


def _close(app, window):
    window.dirty = False
    wait_until(app, lambda: window.preview_worker is None)
    window.close()


def test_scrubbing_uses_quick_preview_then_full_precision_on_release(app, tmp_path):
    window = _window(app, tmp_path)
    window.start_analysis()
    wait_until(app, lambda: window.analysis_worker is None and window.preview_worker is None)
    window.deflicker.mode.setCurrentIndex(1)
    wait_until(app, lambda: window.preview_worker is None)
    window.slider.setSliderDown(True)
    window.navigate(15)
    assert window.pending_preview is None and window.preview_worker.quick
    wait_until(app, lambda: window.preview_worker is None)
    quick = window.viewer.image.toImage().pixelColor(0, 0).red()
    window.slider.setSliderDown(False)  # Emits sliderReleased.
    assert window.preview_worker is not None and not window.preview_worker.quick
    wait_until(app, lambda: window.preview_worker is None)
    precise = window.viewer.image.toImage().pixelColor(0, 0).red()
    # Flat frames: the corrected cached preview matches the corrected source
    # to within JPEG preview rounding.
    assert abs(quick - precise) <= 2 and precise != 45
    _close(app, window)


def test_original_preview_is_never_quick(app, tmp_path):
    window = _window(app, tmp_path)
    window.slider.setSliderDown(True)
    window.navigate(5)
    assert not window.preview_worker.quick
    window.slider.setSliderDown(False)
    _close(app, window)


def test_chart_keeps_its_plot_while_the_cursor_moves(app, tmp_path):
    window = _window(app, tmp_path)
    window.start_analysis()
    wait_until(app, lambda: window.analysis_worker is None and window.preview_worker is None)
    chart = window.chart
    chart.repaint()
    plot = chart._plot
    assert plot is not None and chart._has_curves
    chart.set_current(7)
    chart.repaint()
    assert chart._plot is plot
    chart.set_corrected(list(chart.corrected))
    assert chart._plot is None
    chart.repaint()
    assert chart._plot is not None
    _close(app, window)


def test_frame_table_reuses_cells_when_corrections_change(app, tmp_path):
    window = _window(app, tmp_path)
    window.start_analysis()
    wait_until(app, lambda: window.analysis_worker is None and window.preview_worker is None)
    table = window.frame_table
    cell, before = table.item(3, 9), table.item(3, 9).text()
    window.deflicker.strength.setValue(50)
    assert table.item(3, 9) is cell and cell.text() != before
    assert float(cell.text()) == pytest.approx(float(before) / 2, abs=0.002)
    _close(app, window)


def test_settings_remember_video_and_export_defaults_and_window(app, tmp_path):
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    settings.setValue("defaults/video", json.dumps({"resolution": "4k", "codec": "h265", "fit": "crop",
                                                    "audio_path": "ignored.mp3"}))
    settings.setValue("defaults/export", json.dumps(ExportSettings(format="jpeg", bit_depth=8).to_dict()))
    window = _window(app, tmp_path, settings)
    video = window.sequence.video_settings
    assert (video.resolution, video.codec, video.fit, video.audio_path) == ("4k", "h265", "crop", "")
    assert window.sequence.export_settings.format == "jpeg"
    # Height only: the small offscreen test screen clamps the restored width.
    window.resize(window.width(), window.minimumSizeHint().height() + 13)
    app.processEvents()
    height = window.height()
    _close(app, window)
    assert settings.value("window/geometry") is not None and settings.value("window/splitter") is not None
    restored = MainWindow(tmp_path / "cache2", settings=settings)
    assert restored.height() == height
    restored.close()


def test_invalid_or_missing_settings_fall_back_to_defaults(app, tmp_path):
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    settings.setValue("defaults/video", "{not json")
    settings.setValue("defaults/export", json.dumps({"format": "bmp"}))
    settings.setValue("folders/import", str(tmp_path / "missing"))
    window = MainWindow(tmp_path / "cache", settings=settings)
    assert window.default_video_settings() == VideoSettings()
    assert window.default_export_settings() == ExportSettings()
    assert window.stored_folder("folders/import") == ""
    window.close()
    plain = MainWindow(tmp_path / "cache3")
    assert plain.default_video_settings() == VideoSettings() and plain.stored("anything", 5) == 5
    plain.close()
