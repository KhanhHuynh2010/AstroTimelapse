import hashlib
from pathlib import Path
import struct

import numpy as np
from PIL import Image, ImageOps
from PIL.PngImagePlugin import PngInfo
import pytest
import tifffile

from astrolapse.core.deflicker_engine import (
    DeflickerSettings, apply_exposure, calculate_corrections, corrected_brightness,
    load_corrected_preview, load_source,
)
from astrolapse.core.luminance_analyzer import Analysis, FrameStatistics, srgb_to_linear


def analysis(brightness, target):
    frames = [FrameStatistics(brightness=value) if value is not None else FrameStatistics(error="unavailable")
              for value in brightness]
    return Analysis(frames, target, [None] * len(frames))


def test_ev_formula_strength_limits_and_failed_frames():
    data = analysis([0.1, 0.4, 0.1, None, 0, 1e-12], [0.2, 0.2, 0.8, None, 0.5, 0.5])
    assert calculate_corrections(data, DeflickerSettings()) == pytest.approx([1, -1, 2, None, 0, 0])
    assert calculate_corrections(data, DeflickerSettings(strength=0.5)) == pytest.approx([0.5, -0.5, 1, None, 0, 0])
    for settings in (DeflickerSettings(enabled=False), DeflickerSettings(strength=0)):
        assert calculate_corrections(data, settings) == [0, 0, 0, None, 0, 0]
    estimates = corrected_brightness(data, calculate_corrections(data, DeflickerSettings()))
    assert estimates[:3] == pytest.approx([0.2, 0.2, 0.4])
    assert estimates[3] is None
    assert DeflickerSettings.from_dict(DeflickerSettings().to_dict()) == DeflickerSettings()


@pytest.mark.parametrize("data", [None, [], {"enabled": 1}, {"strength": True}, {"strength": -1},
    {"strength": 1.01}, {"ev_limit": float("inf")}, {"ev_limit": float("nan")},
    {"ev_limit": 11}, {"extra": 2}])
def test_invalid_settings(data):
    with pytest.raises(ValueError):
        DeflickerSettings.from_dict(data)


@pytest.mark.parametrize("dtype", [np.uint8, np.uint16])
def test_linear_exposure_color_balance_quantization_and_identity(dtype):
    maximum = np.iinfo(dtype).max
    pixels = np.array([[[0, 20, 70], [30, 90, 120]], [[0, 0, 0], [250, 255, 255]]], dtype=float)
    pixels = np.rint(pixels / 255 * maximum).astype(dtype)
    unchanged = apply_exposure(pixels, 0)
    assert np.array_equal(unchanged, pixels) and unchanged is not pixels
    before = pixels.copy()
    actual = apply_exposure(pixels, 1)
    linear = srgb_to_linear(pixels.astype(float) / maximum) * 2
    expected = np.where(linear <= 0.0031308, linear * 12.92,
                        1.055 * linear ** (1 / 2.4) - 0.055)
    expected = np.rint(np.clip(expected, 0, 1) * maximum).astype(dtype)
    assert np.array_equal(actual, expected)
    assert np.array_equal(before, pixels)
    assert actual.dtype == pixels.dtype and actual.shape == pixels.shape
    assert actual[-1, -1, -1] == maximum
    # The gain is shared in linear RGB, preserving ratios before clipping/quantization.
    measured = srgb_to_linear(actual[0, 0, 1:].astype(float) / maximum)
    original = srgb_to_linear(pixels[0, 0, 1:].astype(float) / maximum)
    assert measured[1] / measured[0] == pytest.approx(original[1] / original[0], rel=0.04)


def test_alternating_exposure_is_reduced_and_gradual_trend_preserved():
    from astrolapse.core.luminance_analyzer import smooth_brightness

    ramp = 2.0 ** np.linspace(-10, -4, 100)
    flicker = ramp * 2.0 ** np.tile([-0.3, 0.3], 50)
    target = smooth_brightness(flicker.tolist())
    data = analysis(flicker.tolist(), target)
    corrected = corrected_brightness(data, calculate_corrections(data, DeflickerSettings()))
    errors = np.log2(np.asarray(corrected) / ramp)
    assert np.std(errors[10:-10]) < 0.02
    assert abs(np.log2(corrected[-1] / corrected[0]) - 6) < 0.2
    target = smooth_brightness(ramp.tolist())
    assert calculate_corrections(analysis(ramp.tolist(), target), DeflickerSettings()) == pytest.approx([0] * 100, abs=1e-10)


@pytest.mark.parametrize("orientation", range(1, 9))
def test_jpeg_exif_orientation_and_source_preservation(tmp_path, orientation):
    path = tmp_path / "oriented.jpg"
    pixels = np.arange(5 * 8 * 3, dtype=np.uint8).reshape(5, 8, 3)
    exif = Image.Exif()
    exif[274] = orientation
    exif[271] = "Synthetic camera"
    Image.fromarray(pixels).save(path, exif=exif, quality=100, subsampling=0)
    before = hashlib.sha256(path.read_bytes()).digest()
    source = load_source(path)
    with Image.open(path) as image:
        expected = np.asarray(ImageOps.exif_transpose(image))
    assert np.array_equal(source.pixels, expected)
    metadata = Image.Exif()
    metadata.load(source.exif)
    assert metadata[274] == 1 and metadata[271] == "Synthetic camera"
    preview = load_corrected_preview(path, 0, (4, 4))
    assert max(preview.size) <= 4 and preview.mode == "RGB"
    assert hashlib.sha256(path.read_bytes()).digest() == before


def test_16bit_tiff_orientation_planar_white_and_dark_precision(tmp_path):
    path = tmp_path / "night.tif"
    pixels = np.full((3, 4, 6), 32, dtype=np.uint16)
    tifffile.imwrite(path, pixels, photometric="rgb", planarconfig="separate", extratags=[(274, "H", 1, 6, False)])
    source = load_source(path)
    assert source.pixels.shape == (6, 4, 3) and source.pixels.dtype == np.uint16
    assert np.all(apply_exposure(source.pixels, 1) == 64)
    assert source.exif is None
    path = tmp_path / "white.tif"
    tifffile.imwrite(path, np.zeros((4, 6), dtype=np.uint16), photometric="miniswhite")
    assert np.all(load_source(path).pixels == 65535)


def test_unsupported_color_metadata_alpha_and_sample_types(tmp_path):
    path = tmp_path / "profile.png"
    Image.new("RGB", (10, 10)).save(path, icc_profile=b"not a supported ICC profile")
    with pytest.raises(ValueError, match="ICC"):
        load_source(path)
    path = tmp_path / "adobe.jpg"
    exif = Image.Exif()
    exif[40961] = 65535
    Image.new("RGB", (10, 10)).save(path, exif=exif)
    with pytest.raises(ValueError, match="non-sRGB"):
        load_source(path)
    path = tmp_path / "alpha.png"
    Image.new("RGBA", (10, 10)).save(path)
    with pytest.raises(ValueError, match="opaque"):
        load_source(path)
    path = tmp_path / "float.tif"
    tifffile.imwrite(path, np.ones((10, 10), dtype=np.float32))
    with pytest.raises(ValueError, match="unsigned"):
        load_source(path)
    for pixels in (np.ones((2, 3, 4), np.uint8), np.ones((2, 3), np.float32), np.zeros((0, 3), np.uint8)):
        with pytest.raises(ValueError):
            apply_exposure(pixels, 0)
    for ev in (float("nan"), float("inf"), True, 33):
        with pytest.raises(ValueError):
            apply_exposure(np.ones((2, 3), np.uint8), ev)


def test_explicit_png_transfer_and_chromaticity_metadata(tmp_path):
    path = tmp_path / "color.png"
    image = Image.new("RGB", (10, 10), (30, 40, 50))
    standard = (0.3127, 0.329, 0.64, 0.33, 0.30, 0.60, 0.15, 0.06)
    metadata = PngInfo()
    metadata.add(b"gAMA", struct.pack(">I", 45455))
    metadata.add(b"cHRM", struct.pack(">8I", *(round(v * 100000) for v in standard)))
    image.save(path, pnginfo=metadata)
    assert load_source(path).pixels.shape == (10, 10, 3)
    metadata = PngInfo()
    metadata.add(b"gAMA", struct.pack(">I", 100000))
    image.save(path, pnginfo=metadata)
    with pytest.raises(ValueError, match="transfer"):
        load_source(path)
    adobe = list(standard)
    adobe[4:6] = [0.21, 0.71]
    metadata = PngInfo()
    metadata.add(b"cHRM", struct.pack(">8I", *(round(v * 100000) for v in adobe)))
    image.save(path, pnginfo=metadata)
    with pytest.raises(ValueError, match="chromaticity"):
        load_source(path)


def test_tiff_color_tags_and_endian_precision(tmp_path):
    path = tmp_path / "color.tif"
    pixels = np.full((10, 20, 3), 1000, dtype=np.dtype(">u2"))
    tags = [(318, "2I", 2, (3127, 10000, 329, 1000), False),
            (319, "2I", 6, (64, 100, 33, 100, 30, 100, 60, 100, 15, 100, 6, 100), False)]
    tifffile.imwrite(path, pixels, photometric="rgb", extratags=tags, byteorder=">")
    assert np.all(load_source(path).pixels == 1000)
    tags[1] = (319, "2I", 6, (64, 100, 33, 100, 21, 100, 71, 100, 15, 100, 6, 100), False)
    tifffile.imwrite(path, pixels, photometric="rgb", extratags=tags)
    with pytest.raises(ValueError, match="chromaticity"):
        load_source(path)
    tifffile.imwrite(path, pixels, photometric="rgb", extratags=[(40961, "H", 1, 65535, False)])
    with pytest.raises(ValueError, match="non-sRGB"):
        load_source(path)
    exif = Image.Exif()
    exif[34665] = {40961: 65535}
    path = tmp_path / "exif.jpg"
    Image.new("RGB", (10, 10)).save(path, exif=exif)
    with pytest.raises(ValueError, match="non-sRGB"):
        load_source(path)


def test_preview_16bit_quantization_rounding(tmp_path):
    values = np.arange(65536, dtype=np.uint16).reshape(256, 256)
    path = tmp_path / "ramp.tif"
    tifffile.imwrite(path, values)
    preview = np.asarray(load_corrected_preview(path, 0, (256, 256)))
    expected = np.rint(values.astype(float) / 257).astype(np.uint8)
    assert np.array_equal(preview[:, :, 0], expected)
