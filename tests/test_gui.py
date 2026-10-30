import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import time
from pathlib import Path

from PIL import Image
import pytest
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer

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
    assert window.frame_label.text() == "3 / 3"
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
