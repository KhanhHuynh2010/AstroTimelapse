"""10-bit HEVC, crop position, extra resolutions and the render dialog's new controls."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PIL import Image
import pytest
from PySide6.QtWidgets import QApplication
import tifffile

from astrolapse.core.deflicker_engine import apply_exposure, exposure_lut_8_to_16, exposure_lut_8bit
from astrolapse.export import video_encoder as video
from astrolapse.gui.video_dialog import VideoRenderDialog


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_settings_validate_bit_depth_and_crop_position():
    assert video.VideoSettings().bit_depth == 8 and video.VideoSettings().crop_position == 0.5
    assert video.VideoSettings(codec="h265", bit_depth=10).bit_depth == 10
    # Projects saved before these fields existed still load.
    assert video.VideoSettings.from_dict({"resolution": "4k"}) == video.VideoSettings(resolution="4k")
    for bad in ({"bit_depth": 10}, {"codec": "h265", "bit_depth": 12}, {"bit_depth": 8.0},
                {"crop_position": -0.1}, {"crop_position": 1.5}, {"crop_position": float("nan")},
                {"crop_position": "top"}, {"resolution": "8k"}):
        with pytest.raises(ValueError):
            video.VideoSettings.from_dict(bad)


def test_resolutions():
    assert video.VideoSettings(resolution="1440p").dimensions == (2560, 1440)
    assert video.VideoSettings(resolution="1080p-vertical").dimensions == (1080, 1920)
    assert video.VideoSettings(resolution="4k-vertical").dimensions == (2160, 3840)
    assert video.VideoSettings(resolution="source").dimensions is None


def _value(command, flag):
    return command[command.index(flag) + 1]


def test_command_for_8_bit_is_unchanged_and_10_bit_uses_main10(tmp_path):
    out = tmp_path / "o.mp4"
    eight = video._command("ffmpeg", out, video.VideoSettings(codec="h265"), "libx265", 5)
    assert _value(eight, "-pixel_format") == "rgb24" and _value(eight, "-pix_fmt") == "yuv420p"
    assert "-profile:v" not in eight and _value(eight, "-video_size") == "1920x1080"
    ten = video.VideoSettings(codec="h265", bit_depth=10)
    software = video._command("ffmpeg", out, ten, "libx265", 5)
    assert _value(software, "-pixel_format") == "rgb48le" and _value(software, "-pix_fmt") == "yuv420p10le"
    assert _value(software, "-profile:v") == "main10" and "format=yuv420p10le" in _value(software, "-vf")
    for encoder in ("hevc_amf", "hevc_nvenc"):
        hardware = video._command("ffmpeg", out, ten, encoder, 5)
        assert _value(hardware, "-pix_fmt") == "p010le" and _value(hardware, "-profile:v") == "main10"
        assert ("-bitdepth" in hardware) == (encoder == "hevc_amf")
    sized = video._command("ffmpeg", out, video.VideoSettings(resolution="source"), "libx264", 5, (640, 426))
    assert _value(sized, "-video_size") == "640x426"


def test_lut_8_to_16_matches_the_reference_formula():
    np.testing.assert_array_equal(exposure_lut_8_to_16(0), np.arange(256) * 257)
    for ev in (-1.5, 0.4, 2):
        wide = exposure_lut_8_to_16(ev)
        assert wide.dtype == np.uint16 and np.all(np.diff(wide.astype(int)) >= 0)
        # The same curve at 16-bit precision as apply_exposure on expanded 16-bit codes.
        expanded = (np.arange(256, dtype=np.uint16) * 257).reshape(1, 256)
        np.testing.assert_array_equal(wide, apply_exposure(expanded, ev)[0])
        assert np.max(np.abs(np.rint(wide / 257) - exposure_lut_8bit(ev))) <= 1


def test_fit_box_crop_and_pad():
    box, size, offset = video._fit_box((300, 200), (160, 90), "crop", 0.5)
    assert size == (160, 90) and offset == (0, 0)
    assert box == pytest.approx((0, 15.625, 300, 184.375))
    assert video._fit_box((300, 200), (160, 90), "crop", 0)[0] == pytest.approx((0, 0, 300, 168.75))
    assert video._fit_box((300, 200), (160, 90), "crop", 1)[0] == pytest.approx((0, 31.25, 300, 200))
    # A tall source into a wide frame crops along the other axis for vertical video.
    assert video._fit_box((300, 200), (90, 160), "crop", 1)[0] == pytest.approx((187.5, 0, 300, 200))
    box, size, offset = video._fit_box((300, 200), (160, 90), "pad", 0.2)
    assert box == (0, 0, 300, 200) and size == (135, 90) and offset == (12, 0)


def _split_image(path, sixteen=False):
    """Top half dark, bottom half bright, so the crop position is visible."""
    pixels = np.zeros((200, 300, 3), np.uint8)
    pixels[:100], pixels[100:] = 40, 200
    if sixteen:
        tifffile.imwrite(path, pixels.astype(np.uint16) * 257, photometric="rgb")
    else:
        Image.fromarray(pixels).save(path)
    return path


def test_crop_position_selects_the_kept_region_in_8_bit_frames(tmp_path):
    path = _split_image(tmp_path / "a.png")
    top = np.frombuffer(video._prepare_frame(path, 0, (160, 90), "crop", position=0.0), np.uint8).reshape(90, 160, 3)
    bottom = np.frombuffer(video._prepare_frame(path, 0, (160, 90), "crop", position=1.0), np.uint8).reshape(90, 160, 3)
    centre = np.frombuffer(video._prepare_frame(path, 0, (160, 90), "crop"), np.uint8).reshape(90, 160, 3)
    assert np.mean(top == 40) > np.mean(centre == 40) > np.mean(bottom == 40)
    # Half the frame, less the rows where LANCZOS rings next to the edge.
    assert np.mean(centre == 40) == pytest.approx(0.5, abs=0.06)


@pytest.mark.parametrize("sixteen", [False, True])
def test_16_bit_frame_preparation_for_10_bit_output(tmp_path, sixteen):
    path = _split_image(tmp_path / ("a.tif" if sixteen else "a.png"), sixteen)
    data = video._prepare_frame_16(path, 0, (160, 90), "crop", 0.5)
    frame = np.frombuffer(data, "<u2").reshape(90, 160, 3)
    assert frame[5, 80, 0] == 40 * 257 and frame[85, 80, 1] == 200 * 257
    # Padding keeps black bars and the whole picture.
    padded = np.frombuffer(video._prepare_frame_16(path, 0, (160, 90), "pad", 0.5), "<u2").reshape(90, 160, 3)
    assert not padded[:, :12].any() and not padded[:, 148:].any() and padded[5, 80, 2] == 40 * 257
    # A correction is applied at 16-bit precision.
    brighter = np.frombuffer(video._prepare_frame_16(path, 1.0, (160, 90), "crop", 0.5), "<u2").reshape(90, 160, 3)
    assert brighter[5, 80, 0] == exposure_lut_8_to_16(1.0)[40]
    assert abs(int(brighter[5, 80, 0]) - int(exposure_lut_8bit(1.0)[40]) * 257) <= 257


def test_16_bit_preparation_accepts_grayscale(tmp_path):
    path = tmp_path / "g.png"
    Image.new("L", (64, 36), 77).save(path)
    frame = np.frombuffer(video._prepare_frame_16(path, 0, (32, 18), "crop", 0.5), "<u2").reshape(18, 32, 3)
    assert np.all(frame == 77 * 257)


def test_source_dimensions_are_even_and_bounded(tmp_path):
    odd = tmp_path / "odd.png"
    Image.new("RGB", (301, 201)).save(odd)
    assert video._source_dimensions([odd], None, None) == (300, 200)
    tiny = tmp_path / "tiny.png"
    Image.new("RGB", (9, 9)).save(tiny)
    with pytest.raises(ValueError):
        video._source_dimensions([tiny], None, None)
    with pytest.raises(ValueError):
        video._source_dimensions([tmp_path / "missing.png"], None, None)


def test_quality_scale_maps_and_keeps_off_grid_values(app, tmp_path):
    from astrolapse.gui.video_dialog import QUALITY_LEVELS, level_for_quality

    values = [QUALITY_LEVELS[level][0] for level in range(1, 11)]
    assert values == sorted(values, reverse=True)  # higher level, lower encoder value
    assert all(level_for_quality(QUALITY_LEVELS[level][0]) == level for level in QUALITY_LEVELS)
    assert level_for_quality(0) == 10 and level_for_quality(51) == 1
    assert level_for_quality(21) == 7  # tie between 20 and 22 goes to better quality
    # A saved value off the grid is rendered unchanged until the slider moves.
    dialog = VideoRenderDialog(tmp_path, video.VideoSettings(quality=21))
    assert dialog.quality.value() == 7 and dialog.settings().quality == 21
    dialog.quality.setValue(8)
    dialog.quality.setValue(7)
    assert dialog.settings().quality == 20
    dialog.close()


def test_crop_choices_name_the_kept_edge(app, tmp_path):
    settings = video.VideoSettings(resolution="4k", fit="crop", crop_position=0.0)
    dialog = VideoRenderDialog(tmp_path, settings, source_size=(4096, 2736))
    assert dialog.crop_position.count() == 3 and dialog.settings().crop_position == 0.0
    assert dialog.crop_position.currentText() == "Keep top — crop bottom"
    dialog.crop_position.setCurrentIndex(dialog.crop_position.findData(1.0))
    assert dialog.crop_position.currentText() == "Keep bottom — crop top"
    assert dialog.settings().crop_position == 1.0
    # A 3:2 frame in a vertical video loses its sides instead.
    dialog.resolution.setCurrentIndex(dialog.resolution.findData("4k-vertical"))
    assert dialog.crop_position.currentText() == "Keep right — crop left"
    dialog.close()
    # A panorama wider than 16:9 also loses its sides in a landscape video.
    dialog = VideoRenderDialog(tmp_path, settings, source_size=(6000, 2000))
    assert dialog.crop_position.currentText() == "Keep left — crop right"
    dialog.close()
    # A saved position between the choices is kept unchanged.
    dialog = VideoRenderDialog(tmp_path, video.VideoSettings(fit="crop", crop_position=0.25))
    assert dialog.crop_position.count() == 4 and dialog.settings().crop_position == 0.25
    assert dialog.crop_position.currentText().startswith("Saved setting — crop 25% from top")
    dialog.close()


def test_dialog_controls_round_trip(app, tmp_path):
    initial = video.VideoSettings(resolution="4k", codec="h265", bit_depth=10, fit="crop",
                                  crop_position=0.25, quality=18)
    dialog = VideoRenderDialog(tmp_path, initial, frame_count=48)
    assert dialog.settings() == initial
    assert "48 frames" in dialog.length.text() and "0:02.0" in dialog.length.text()
    assert dialog.quality.value() == 8 and dialog.crop_position.isEnabled()
    assert dialog.quality_label.text() == "8 / 10 — High"
    # H.264 cannot be 10-bit: the choice is reset and disabled.
    dialog.codec.setCurrentIndex(dialog.codec.findData("h264"))
    assert dialog.settings().bit_depth == 8 and not dialog.bit_depth.isEnabled()
    dialog.quality.setValue(5)
    assert dialog.settings().quality == 24
    dialog.quality.setValue(10)
    assert dialog.settings().quality == 14
    dialog.fit.setCurrentIndex(dialog.fit.findData("pad"))
    assert not dialog.crop_position.isEnabled()
    dialog.resolution.setCurrentIndex(dialog.resolution.findData("source"))
    assert dialog.settings().resolution == "source"
    dialog.close()
