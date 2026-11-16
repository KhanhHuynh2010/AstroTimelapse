"""Viewer zoom/pan and loading the full-resolution frame when zoomed in."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import time

from PIL import Image
import pytest
from PySide6.QtCore import QPointF
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from astrolapse.core.deflicker_engine import load_corrected_preview
from astrolapse.gui.image_viewer import MAX_ZOOM, ImageViewer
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


def _viewer(app, image_size=(400, 200), source_width=1600):
    viewer = ImageViewer()
    viewer.resize(602, 402)
    viewer.show()
    app.processEvents()
    image = QImage(*image_size, QImage.Format.Format_RGB888)
    image.fill(0x336699)
    viewer.show_image(image, source_width)
    return viewer


def test_fit_is_the_default_and_zoom_is_in_source_pixels(app):
    viewer = _viewer(app)
    assert viewer.zoom is None and viewer.zoom_text() == "Fit" and not viewer.wants_detail()
    area = viewer._area()
    # A 400 px preview of a 1600 px frame, fitted: screen px per source px.
    assert viewer.fit_zoom() == pytest.approx(min(area.width() / 400, area.height() / 200) / 4)
    events = []
    viewer.zoom_changed.connect(lambda: events.append("zoom"))
    viewer.detail_needed.connect(lambda: events.append("detail"))
    viewer.toggle_actual_size()
    assert viewer.zoom == 1.0 and viewer.zoom_text() == "100%" and viewer.wants_detail()
    assert events == ["zoom", "detail"]
    assert viewer._display_size() == pytest.approx((1600, 800))
    viewer.repaint()
    viewer.toggle_actual_size()
    assert viewer.zoom is None and viewer.center == QPointF(0.5, 0.5) and events[-1] == "zoom"
    viewer.close()


def test_zoom_keeps_the_anchor_point_and_clamps_panning(app):
    viewer = _viewer(app, source_width=400)
    anchor = QPointF(450, 150)
    before = viewer._target()
    point = ((anchor.x() - before.left()) / before.width(), (anchor.y() - before.top()) / before.height())
    viewer.set_zoom(4.0, anchor)
    after = viewer._target()
    assert (anchor.x() - after.left()) / after.width() == pytest.approx(point[0])
    assert (anchor.y() - after.top()) / after.height() == pytest.approx(point[1])
    assert not viewer.wants_detail()  # The image already is the source.
    # Panning far past the edge stops at the image border.
    viewer.center = QPointF(5, -5)
    viewer._clamp_center()
    target, area = viewer._target(), viewer._area()
    assert target.right() == pytest.approx(area.right()) and target.top() == pytest.approx(area.top())
    viewer.set_zoom(1000)
    assert viewer.zoom == MAX_ZOOM
    viewer.set_zoom(0.0001)
    assert viewer.zoom is None
    viewer.close()


def test_message_clears_the_image_and_zoom_needs_an_image(app):
    viewer = _viewer(app)
    viewer.message("Frame unavailable")
    assert viewer.image.isNull() and viewer.text() == "Frame unavailable"
    viewer.toggle_actual_size()
    assert viewer.zoom is None
    viewer.repaint()
    image = QImage(40, 20, QImage.Format.Format_RGB888)
    image.fill(0)
    viewer.show_image(image)
    assert viewer.text() == "" and viewer.source_width == 40
    viewer.close()


def test_full_size_corrected_preview(tmp_path):
    path = tmp_path / "big.png"
    Image.new("RGB", (2400, 1600), (60, 60, 60)).save(path)
    assert load_corrected_preview(path, 0.5).size == (1500, 1000)
    assert load_corrected_preview(path, 0.5, size=None).size == (2400, 1600)


def test_zooming_loads_the_full_resolution_frame(app, tmp_path):
    source = tmp_path / "photos"
    source.mkdir()
    for index in range(4):
        Image.new("RGB", (2400, 1600), (50 + index, 60, 70)).save(source / f"frame{index}.png")
    window = MainWindow(tmp_path / "cache")
    window.show()
    window.start_import(source)
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    assert window.viewer.image.width() == 1500 and window.viewer.source_width == 2400
    assert window.zoom_button.text() == "Fit"
    window.zoom_button.click()
    assert window.zoom_button.text() == "100%" and window.preview_worker.full
    wait_until(app, lambda: window.preview_worker is None)
    assert window.viewer.image.width() == 2400 and not window.viewer.wants_detail()
    # Zoom stays while browsing, and each frame arrives at full resolution.
    window.navigate(2)
    wait_until(app, lambda: window.preview_worker is None)
    assert window.viewer.zoom == 1.0 and window.viewer.image.width() == 2400
    assert window.viewer.image.toImage().pixelColor(0, 0).red() == 52
    # Scrubbing uses the cached preview; releasing restores the full frame.
    window.slider.setSliderDown(True)
    window.navigate(3)
    assert not window.preview_worker.full
    wait_until(app, lambda: window.preview_worker is None)
    window.slider.setSliderDown(False)
    assert window.preview_worker.full
    wait_until(app, lambda: window.preview_worker is None)
    window.zoom_button.click()
    window.navigate(1)
    assert not window.preview_worker.full
    wait_until(app, lambda: window.preview_worker is None)
    assert window.viewer.image.width() == 1500
    window.dirty = False
    window.close()
