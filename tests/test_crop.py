"""Crop framing chosen in the viewer and applied when rendering video."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json

import numpy as np
from PIL import Image
import pytest
import tifffile
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from astrolapse.core import crop_geometry as crop
from astrolapse.export import video_encoder as video
from astrolapse.gui.image_viewer import ImageViewer
from astrolapse.gui.video_dialog import VideoRenderDialog


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


# Geometry --------------------------------------------------------------------
def test_largest_crop_fills_one_axis_with_the_requested_shape():
    size = (6000, 4000)  # 3:2 camera frame
    ratio_n = crop.normalized_ratio(16 / 9, size)
    left, top, width, height = crop.largest_crop(ratio_n)
    assert width == pytest.approx(1) and left == pytest.approx(0)
    assert width * size[0] / (height * size[1]) == pytest.approx(16 / 9)
    assert top == pytest.approx((1 - height) / 2)
    vertical = crop.largest_crop(crop.normalized_ratio(9 / 16, size))
    assert vertical[3] == pytest.approx(1) and vertical[2] * 6000 / 4000 == pytest.approx(9 / 16)
    assert crop.largest_crop(crop.normalized_ratio(crop.aspect_ratio("original", size), size)) == \
        pytest.approx((0, 0, 1, 1))


def test_move_and_resize_stay_inside_the_frame_and_keep_the_shape():
    rect = (0.2, 0.2, 0.5, 0.25)
    assert crop.move_crop(rect, 0.9, -0.9) == pytest.approx((0.5, 0, 0.5, 0.25))
    ratio_n = 2.0
    resized = crop.resize_crop((0.2, 0.2), (0.9, 0.3), ratio_n)
    assert resized[2] / resized[3] == pytest.approx(ratio_n) and resized[:2] == pytest.approx((0.2, 0.2))
    # Dragging past the frame edge stops at the edge with the shape kept.
    huge = crop.resize_crop((0.2, 0.2), (5, 5), ratio_n)
    assert huge[0] + huge[2] <= 1 + 1e-9 and huge[1] + huge[3] <= 1 + 1e-9
    assert huge[2] / huge[3] == pytest.approx(ratio_n)
    # Dragging to the top-left of the anchor grows the other way.
    back = crop.resize_crop((0.8, 0.8), (0.1, 0.6), ratio_n)
    assert back[0] + back[2] == pytest.approx(0.8) and back[1] + back[3] == pytest.approx(0.8)
    # A drag onto the anchor itself keeps a usable minimum size.
    tiny = crop.resize_crop((0.5, 0.5), (0.5, 0.5), ratio_n)
    assert tiny[3] >= video.MIN_CROP_FRACTION


def test_reshape_keeps_the_crop_centre():
    rect = crop.reshape_crop((0.0, 0.1, 0.4, 0.4), 1.0)
    assert (rect[0] + rect[2] / 2, rect[1] + rect[3] / 2) == pytest.approx((0.5, 0.5))
    off_centre = crop.reshape_crop((0.6, 0.3, 0.2, 0.2), 0.5)
    assert off_centre[3] == pytest.approx(1) and off_centre[0] + off_centre[2] / 2 == pytest.approx(0.7)


# Settings --------------------------------------------------------------------
def test_video_settings_validate_and_round_trip_the_crop():
    settings = video.VideoSettings(crop_rect=[0.1, 0.2, 0.5, 0.4], crop_aspect="16:9")
    assert settings.crop_rect == (0.1, 0.2, 0.5, 0.4)
    restored = video.VideoSettings.from_dict(json.loads(json.dumps(settings.to_dict())))
    assert restored == settings
    assert video.VideoSettings().crop_rect is None  # Old projects: no crop.
    for bad in ({"crop_rect": (0.6, 0, 0.5, 0.5), "crop_aspect": "1:1"},
                {"crop_rect": (0, 0, 0, 0.5), "crop_aspect": "1:1"},
                {"crop_rect": (0, 0, float("nan"), 0.5), "crop_aspect": "1:1"},
                {"crop_rect": (0, 0, 1), "crop_aspect": "1:1"},
                {"crop_rect": (0, 0, 1, 1), "crop_aspect": ""},
                {"crop_aspect": "16:9"},
                {"crop_rect": (0, 0, 1, 1), "crop_aspect": "7:5"}):
        with pytest.raises(ValueError):
            video.VideoSettings(**bad)


def test_crop_box_scales_to_any_frame_size():
    rect = (0.25, 0.5, 0.5, 0.25)
    assert video.crop_box((400, 200), rect) == (100, 100, 300, 150)
    assert video.crop_box((4000, 2000), rect) == (1000, 1000, 3000, 1500)
    assert video.crop_box((400, 200), None) == (0, 0, 400, 200)


# Rendering -------------------------------------------------------------------
def _quadrants(path, sixteen=False):
    """300 x 200 frame: left half value 40, right half 200; a red top-right square."""
    pixels = np.zeros((200, 300, 3), np.uint8)
    pixels[:, :150], pixels[:, 150:] = 40, 200
    pixels[:50, 250:] = (255, 0, 0)
    if sixteen:
        tifffile.imwrite(path, pixels.astype(np.uint16) * 257, photometric="rgb")
    else:
        Image.fromarray(pixels).save(path)
    return path


def test_8_bit_render_keeps_only_the_crop_region(tmp_path):
    path = _quadrants(tmp_path / "a.png")
    # The right half of the frame, full height: 150 x 200 = 3:4.
    region = (0.5, 0.0, 0.5, 1.0)
    frame = np.frombuffer(video._prepare_frame(path, 0, (90, 120), "crop", region=region),
                          np.uint8).reshape(120, 90, 3)
    assert frame[60, 5, 1] == 200 and frame[60, 45, 1] == 200  # no dark left half
    assert tuple(frame[5, 85]) == (255, 0, 0)  # the red corner is still the top-right
    whole = np.frombuffer(video._prepare_frame(path, 0, (90, 120), "crop"), np.uint8).reshape(120, 90, 3)
    assert whole[60, 5, 1] == 40  # without a region the dark half is visible


def test_16_bit_render_keeps_only_the_crop_region(tmp_path):
    path = _quadrants(tmp_path / "a.tif", sixteen=True)
    region = (0.0, 0.0, 0.5, 1.0)  # left half
    frame = np.frombuffer(video._prepare_frame_16(path, 0, (90, 120), "crop", 0.5, region=region),
                          "<u2").reshape(120, 90, 3)
    assert frame[60, 5, 0] == 40 * 257 and frame[60, 85, 0] == 40 * 257


def test_source_resolution_uses_the_crop_size(tmp_path):
    path = _quadrants(tmp_path / "a.png")
    assert video._source_dimensions([path], None, None) == (300, 200)
    assert video._source_dimensions([path], None, None, (0.1, 0.1, 0.5, 0.45)) == (150, 90)


@pytest.mark.parametrize("bit_depth", [8, 10])
def test_render_attempt_sends_cropped_frames(tmp_path, monkeypatch, bit_depth):
    from tests.test_parallel_processing import FakeFFmpeg
    FakeFFmpeg.instances = []
    monkeypatch.setattr(video.subprocess, "Popen", FakeFFmpeg)
    path = _quadrants(tmp_path / "a.png")
    region = (0.5, 0.0, 0.5, 1.0)
    settings = video.VideoSettings(resolution="1080p-vertical", fit="crop", crop_rect=region,
                                   crop_aspect="original", codec="h265" if bit_depth == 10 else "h264",
                                   bit_depth=bit_depth)
    signature = video.source_signature(path)
    video._run_attempt("ffmpeg", tmp_path / "o.mp4", settings, "libx264", [path], [signature], [0.0],
                       __import__("threading").Event(), lambda *args: None)
    if bit_depth == 8:
        expected = video._prepare_frame(path, 0.0, (1080, 1920), "crop", region=region)
    else:
        expected = video._prepare_frame_16(path, 0.0, (1080, 1920), "crop", 0.5, region=region)
    assert bytes(FakeFFmpeg.instances[0].data) == expected


# Viewer ----------------------------------------------------------------------
def _viewer(app):
    viewer = ImageViewer()
    viewer.resize(602, 402)
    viewer.show()
    app.processEvents()
    image = QImage(400, 200, QImage.Format.Format_RGB888)
    image.fill(0x336699)
    viewer.show_image(image, 400)
    return viewer


def test_viewer_drag_moves_and_resizes_the_crop(app):
    viewer = _viewer(app)
    edits = []
    viewer.crop_changed.connect(edits.append)
    viewer.set_crop((0.25, 0.25, 0.5, 0.5), 1.0, editing=True)
    box = viewer._crop_target()
    start = box.center().toPoint()
    QTest.mousePress(viewer, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(viewer, start + QPointF(box.width() / 5, 0).toPoint())
    QTest.mouseRelease(viewer, Qt.MouseButton.LeftButton, pos=start + QPointF(box.width() / 5, 0).toPoint())
    assert edits and edits[-1][0] == pytest.approx(0.35, abs=0.01) and edits[-1][1] == pytest.approx(0.25)
    # Drag the bottom-right corner inwards: top-left stays, shape stays.
    box = viewer._crop_target()
    corner = box.bottomRight().toPoint()
    inner = (box.bottomRight() - QPointF(box.width() / 2, box.height() / 2)).toPoint()
    QTest.mousePress(viewer, Qt.MouseButton.LeftButton, pos=corner)
    QTest.mouseMove(viewer, inner)
    QTest.mouseRelease(viewer, Qt.MouseButton.LeftButton, pos=inner)
    left, top, width, height = edits[-1]
    assert (left, top) == pytest.approx((0.35, 0.25), abs=0.01)
    assert width / height == pytest.approx(1.0) and width == pytest.approx(0.25, abs=0.02)
    viewer.repaint()
    # Done: only the crop is shown; the crop is not editable then.
    viewer.set_crop(edits[-1], editing=False)
    assert viewer.showing_crop_only() and viewer._crop_hit(viewer._area().center()) is None
    viewer.repaint()
    viewer.set_crop(None)
    assert viewer.crop is None and not viewer.crop_editing
    viewer.close()


def test_crop_preview_shows_only_the_cropped_pixels(app):
    viewer = ImageViewer()
    viewer.resize(402, 402)
    viewer.show()
    app.processEvents()
    image = QImage(400, 200, QImage.Format.Format_RGB888)
    image.fill(0x000000)
    for x in range(200, 400):
        for y in range(200):
            image.setPixel(x, y, 0xFFFFFF)
    viewer.show_image(image, 400)
    viewer.set_crop((0.5, 0.0, 0.5, 1.0), 0.5, editing=False)  # the white half
    grab = viewer.grab().toImage()
    centre = grab.pixelColor(201, 201)
    assert centre.red() > 240 and centre.green() > 240
    viewer.close()


# Render dialog ---------------------------------------------------------------
def test_render_dialog_keeps_and_describes_the_crop(app, tmp_path):
    settings = video.VideoSettings(resolution="4k", fit="crop", crop_rect=(0.0, 0.0, 1.0, 0.75),
                                   crop_aspect="16:9")
    dialog = VideoRenderDialog(tmp_path, settings, frame_count=10, source_size=(6000, 4000))
    assert dialog.source_size == (6000, 3000)
    assert "16:9" in dialog.crop_info.text() and "6000 × 3000" in dialog.crop_info.text()
    chosen = dialog.settings()
    assert chosen.crop_rect == settings.crop_rect and chosen.crop_aspect == "16:9"
    plain = VideoRenderDialog(tmp_path, video.VideoSettings(), source_size=(6000, 4000))
    assert plain.settings().crop_rect is None and plain.crop_info.text().startswith("None")
    dialog.close()
    plain.close()


# Main window -----------------------------------------------------------------
def test_main_window_crop_controls_and_project_round_trip(app, tmp_path):
    import time
    from astrolapse.core.project_manager import load_project, save_project
    from astrolapse.gui.main_window import MainWindow

    def wait_until(condition):
        deadline = time.monotonic() + 20
        while not condition():
            app.processEvents()
            if time.monotonic() > deadline:
                raise AssertionError("Background GUI operation timed out")
            time.sleep(0.005)
        app.processEvents()

    source = tmp_path / "photos"
    source.mkdir()
    for index in range(3):
        Image.new("RGB", (600, 400), (50 + index, 60, 70)).save(source / f"frame{index}.png")
    window = MainWindow(tmp_path / "cache")
    window.show()
    assert not window.crop_shape.isEnabled() and not window.crop_button.isEnabled()
    window.start_import(source)
    wait_until(lambda: window.import_worker is None and window.preview_worker is None)
    assert window.crop_shape.currentData() == "" and window.viewer.crop is None
    assert not window.crop_button.isEnabled()
    window.crop_shape.setCurrentIndex(window.crop_shape.findData("16:9"))
    settings = window.sequence.video_settings
    assert settings.crop_aspect == "16:9" and window.dirty
    left, top, width, height = settings.crop_rect
    assert width * 600 / (height * 400) == pytest.approx(16 / 9) and width == pytest.approx(1)
    assert window.viewer.crop_editing and window.crop_button.isChecked() and window.crop_button.text() == "Done"
    window.viewer.repaint()
    # A viewer edit is stored in the project's video settings.
    window.viewer.crop_changed.emit((0.1, 0.1, 0.5, 0.5 * 600 / 400 * 9 / 16))
    assert window.sequence.video_settings.crop_rect[0] == pytest.approx(0.1)
    window.crop_button.click()  # Done: the viewer shows the crop only.
    assert not window.viewer.crop_editing and window.viewer.showing_crop_only()
    window.viewer.repaint()
    project = tmp_path / "p.astrolapse"
    save_project(project, window.sequence, 0)
    restored, _ = load_project(project)
    assert restored.video_settings.crop_rect == pytest.approx(window.sequence.video_settings.crop_rect)
    assert restored.video_settings.crop_aspect == "16:9"
    # Playback leaves the editing mode so it shows the video framing.
    window.crop_button.click()
    assert window.viewer.crop_editing
    window.toggle_playback()
    assert not window.viewer.crop_editing and window.viewer.crop is not None
    window.stop_playback()
    window.crop_shape.setCurrentIndex(window.crop_shape.findData(""))
    assert window.sequence.video_settings.crop_rect is None and window.viewer.crop is None
    assert not window.crop_button.isEnabled()
    window.dirty = False
    window.close()
