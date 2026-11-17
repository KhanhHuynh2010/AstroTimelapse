import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import time
from pathlib import Path

from PIL import Image
import pytest
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from threading import Event

from astrolapse.gui.main_window import MainWindow
from astrolapse.core.project_manager import save_project, load_project


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def wait_until(app, condition):
    end = time.monotonic() + 15
    while not condition():
        app.processEvents()
        if time.monotonic() > end:
            raise AssertionError("Timed out waiting for background worker")
        time.sleep(0.005)
    app.processEvents()


def test_import_navigation_save_reopen(app, tmp_path):
    source = tmp_path / "photos"
    source.mkdir()
    for i in range(3):
        Image.new("RGB", (80, 40), (i * 60, 20, 40)).save(source / f"frame{i}.jpg")
    window = MainWindow(tmp_path / "cache")
    window.show()
    window.start_import(source)
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    assert window.browser.count() == 3
    assert not window.viewer.image.isNull()
    window.navigate(2)
    wait_until(app, lambda: window.preview_worker is None)
    assert window.slider.value() == 2
    assert window.browser.currentRow() == 2
    assert window.frame_label.text().startswith("3 / 3 ")
    window.project_path = tmp_path / "test.astrolapse"
    assert window.save()
    sequence, current = load_project(window.project_path)
    window.navigate(0)
    wait_until(app, lambda: window.preview_worker is None)
    window.start_import(Path(sequence.folder), sequence.frames, current, window.project_path)
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    assert window.current == 2
    assert not window.dirty
    assert not window.viewer.image.isNull()
    window.dirty = False
    window.close()


def test_600_frame_gui_remains_responsive(app, tmp_path):
    source = tmp_path / "photos"
    source.mkdir()
    for i in range(600):
        Image.new("RGB", (64, 32), (i % 256, 40, 80)).save(source / f"frame{i}.jpg")
    window = MainWindow(tmp_path / "cache")
    window.show()
    ticks = []
    timer = QTimer()
    timer.setInterval(10)
    timer.timeout.connect(lambda: ticks.append(1))
    timer.start()
    window.start_import(source)
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    timer.stop()
    assert ticks
    assert window.browser.count() == 600
    assert window.sequence.frames[-1].endswith("frame599.jpg")
    window.navigate(599)
    wait_until(app, lambda: window.preview_worker is None)
    assert not window.viewer.image.isNull()
    ticks.clear()
    timer.start()
    window.start_analysis()
    wait_until(app, lambda: window.analysis_worker is None)
    timer.stop()
    assert ticks
    assert len(window.sequence.analysis.frames) == 600
    assert not any(frame.error for frame in window.sequence.analysis.frames)
    window.dirty = False
    window.close()


def test_cancel_keeps_previous_project(app, tmp_path):
    source = tmp_path / "photos"
    source.mkdir()
    Image.new("RGB", (20, 20)).save(source / "1.jpg")
    window = MainWindow(tmp_path / "cache")
    window.start_import(source)
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    previous = window.sequence
    window.start_import(source)
    window.cancel_import()
    wait_until(app, lambda: window.import_worker is None)
    assert window.sequence is previous
    window.dirty = False
    window.close()


def test_analysis_graph_smoothing_save_reopen(app, tmp_path, monkeypatch):
    source = tmp_path / "photos"
    source.mkdir()
    for index, value in enumerate((60, 100, 60, 100, 60)):
        Image.new("RGB", (80, 40), (value, value, value)).save(source / f"{index}.png")
    window = MainWindow(tmp_path / "cache")
    window.show()
    window.start_import(source)
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    window.start_analysis()
    wait_until(app, lambda: window.analysis_worker is None)
    analysis = window.sequence.analysis
    assert analysis is window.chart.analysis
    assert "Linear luminance" in window.analysis_info.text()
    rect = window.chart.plot_rect()
    QTest.mouseClick(window.chart, Qt.MouseButton.LeftButton,
                     pos=QPoint(int(rect.right()), int(rect.center().y())))
    wait_until(app, lambda: window.preview_worker is None)
    assert window.current == 4

    def unexpected_decode(*args):
        raise AssertionError("Smoothing should reuse existing measurements")

    monkeypatch.setattr("astrolapse.core.luminance_analyzer.load_luminance", unexpected_decode)
    window.smoothing.setValue(10)
    window.smoothing_changed()
    wait_until(app, lambda: window.analysis_worker is None)
    assert window.sequence.analysis.window == 11
    assert window.sequence.analysis.frames is analysis.frames
    assert not any(frame.error for frame in window.sequence.analysis.frames)
    window.project_path = tmp_path / "analyzed.astrolapse"
    assert window.save()
    sequence, current = load_project(window.project_path)
    window.start_import(Path(sequence.folder), sequence.frames, current, window.project_path,
                         sequence.analysis, sequence.smoothing_window)
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    assert window.sequence.analysis.to_dict() == sequence.analysis.to_dict()
    assert window.smoothing.value() == 11 and not window.dirty
    window.new_project()
    assert window.chart.analysis is None and not window.analyze_action.isEnabled()
    window.close()


def test_side_panel_analyze_button_unlocks_deflicker(app, tmp_path):
    source = tmp_path / "photos"
    source.mkdir()
    Image.new("RGB", (40, 20), (50, 50, 50)).save(source / "1.jpg")
    window = MainWindow(tmp_path / "cache")
    assert not window.deflicker.analyze_button.isEnabled()
    window.start_import(source)
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    assert window.deflicker.analyze_button.isEnabled()
    assert not window.deflicker.controls.isEnabled()
    window.deflicker.analyze_button.click()
    wait_until(app, lambda: window.analysis_worker is None)
    assert window.sequence.analysis is not None
    assert window.deflicker.controls.isEnabled()
    window.dirty = False
    window.close()


def test_cancel_analysis_retains_previous_results(app, tmp_path, monkeypatch):
    import astrolapse.core.luminance_analyzer as analyzer

    source = tmp_path / "photos"
    source.mkdir()
    Image.new("RGB", (40, 20), (50, 50, 50)).save(source / "1.jpg")
    window = MainWindow(tmp_path / "cache")
    window.start_import(source)
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    window.start_analysis()
    wait_until(app, lambda: window.analysis_worker is None)
    previous = window.sequence.analysis
    window.dirty = False
    entered, release = Event(), Event()
    original = analyzer.load_luminance

    def gated_decode(*args):
        entered.set()
        if not release.wait(5):
            raise RuntimeError("Test decode gate timed out")
        return original(*args)

    monkeypatch.setattr(analyzer, "load_luminance", gated_decode)
    try:
        window.start_analysis()
        wait_until(app, entered.is_set)
        assert not window.actions[0].isEnabled()
        window.cancel_import()
    finally:
        release.set()
    wait_until(app, lambda: window.analysis_worker is None)
    assert window.sequence.analysis is previous
    assert not window.dirty
    assert window.analyze_action.isEnabled()
    window.close()
