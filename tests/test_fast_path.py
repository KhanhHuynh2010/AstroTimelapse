"""The Pillow-only 8-bit path must equal the NumPy reference path byte for byte."""
import numpy as np
from PIL import Image
import pytest

from astrolapse.core.deflicker_engine import (
    _exposure_reference, apply_exposure, is_pillow_source, load_corrected_preview,
    load_corrected_rgb, load_source,
)
from astrolapse.gui.video_dialog import unused_path


def _reference(path, ev):
    return np.asarray(Image.fromarray(apply_exposure(load_source(path).pixels, ev)).convert("RGB"))


@pytest.mark.parametrize("ev", [0, 0.37, -1.25, 2])
def test_apply_exposure_8bit_matches_reference_formula(ev):
    rng = np.random.default_rng(3)
    for shape in ((7, 9, 3), (7, 9)):
        pixels = rng.integers(0, 256, shape, dtype=np.uint8)
        result = apply_exposure(pixels, ev)
        assert result.dtype == np.uint8 and result.shape == shape and result.flags.writeable
        np.testing.assert_array_equal(result, _exposure_reference(pixels, ev))
    # Non-contiguous input (an oriented view) is handled too.
    view = rng.integers(0, 256, (6, 8, 3), dtype=np.uint8)[::-1, ::2]
    np.testing.assert_array_equal(apply_exposure(view, 1), _exposure_reference(view, 1))


@pytest.mark.parametrize("orientation", range(1, 9))
@pytest.mark.parametrize("ev", [0, 0.5])
def test_load_corrected_rgb_matches_load_source_for_every_orientation(tmp_path, orientation, ev):
    rng = np.random.default_rng(orientation)
    image = Image.fromarray(rng.integers(0, 256, (5, 8, 3), dtype=np.uint8))
    exif = Image.Exif()
    exif[274] = orientation
    path = tmp_path / "frame.png"
    image.save(path, exif=exif)
    np.testing.assert_array_equal(np.asarray(load_corrected_rgb(path, ev)), _reference(path, ev))


@pytest.mark.parametrize("mode", ["L", "1", "P", "RGB"])
def test_load_corrected_rgb_matches_load_source_for_every_mode(tmp_path, mode):
    rng = np.random.default_rng(5)
    image = Image.fromarray(rng.integers(0, 256, (6, 7, 3), dtype=np.uint8)).convert(mode)
    path = tmp_path / "frame.png"
    image.save(path)
    np.testing.assert_array_equal(np.asarray(load_corrected_rgb(path, 0.8)), _reference(path, 0.8))


def test_load_corrected_rgb_jpeg_and_preview(tmp_path):
    rng = np.random.default_rng(7)
    path = tmp_path / "frame.jpg"
    Image.fromarray(rng.integers(0, 256, (40, 60, 3), dtype=np.uint8)).save(path, quality=90)
    np.testing.assert_array_equal(np.asarray(load_corrected_rgb(path, -0.6)), _reference(path, -0.6))
    preview = load_corrected_preview(path, -0.6, size=(30, 30))
    assert preview.mode == "RGB" and preview.size == (30, 20)


def test_load_corrected_rgb_rejects_what_load_source_rejects(tmp_path):
    rgba = tmp_path / "alpha.png"
    Image.new("RGBA", (4, 4)).save(rgba)
    bad = tmp_path / "orientation.png"
    exif = Image.Exif()
    exif[274] = 9
    Image.new("RGB", (4, 4)).save(bad, exif=exif)
    for path in (rgba, bad):
        with pytest.raises(ValueError):
            load_source(path)
        with pytest.raises(ValueError):
            load_corrected_rgb(path, 0.5)
    with pytest.raises(ValueError):
        load_corrected_rgb(bad, float("nan"))


def test_is_pillow_source():
    assert is_pillow_source("a.JPG") and is_pillow_source("a.png")
    assert not is_pillow_source("a.tif") and not is_pillow_source("a.TIFF") and not is_pillow_source("a.arw")


def test_unused_path_adds_a_numbered_suffix(tmp_path):
    target = tmp_path / "AstroLapse.mp4"
    assert unused_path(target) == target
    target.write_bytes(b"x")
    assert unused_path(target) == tmp_path / "AstroLapse-002.mp4"
    (tmp_path / "AstroLapse-002.mp4").write_bytes(b"x")
    assert unused_path(target) == tmp_path / "AstroLapse-003.mp4"
