"""Real LibRaw checks using generated generic DNGs, not camera compatibility tests."""
import hashlib
import json
from pathlib import Path
from threading import Event

import numpy as np
import pytest
import tifffile

from astrolapse.core.deflicker_engine import DeflickerSettings
from astrolapse.core.luminance_analyzer import analyze_sequence
from astrolapse.core.raw_decoder import RawSettings, decode_raw
from astrolapse.core.sequence_manager import PreviewCache, scan
from astrolapse.export.image_exporter import ExportSettings, export_sequence


def write_synthetic_dng(path, value, width=64, height=48):
    """Write an uncompressed 12-bit Bayer mosaic stored in uint16 TIFF samples.

    This generic DNG has no camera-specific compression or Sony ARW metadata;
    successful decoding cannot establish support for any physical camera.
    """
    pixels = np.full((height, width), value, dtype=np.uint16)
    matrix = (1, 1, 0, 1, 0, 1, 0, 1, 1, 1, 0, 1, 0, 1, 0, 1, 1, 1)
    tags = [
        (271, "s", 0, "AstroLapse", False),
        (272, "s", 0, "Generic synthetic DNG", False),
        (33421, "H", 2, (2, 2), False),  # CFARepeatPatternDim
        (33422, "B", 4, (0, 1, 1, 2), False),  # RGGB Bayer pattern
        (50706, "B", 4, (1, 4, 0, 0), False),  # DNGVersion
        (50707, "B", 4, (1, 1, 0, 0), False),  # DNGBackwardVersion
        (50708, "s", 0, "AstroLapse generic synthetic DNG", False),
        (50710, "B", 3, (0, 1, 2), False),  # CFAPlaneColor: R,G,B
        (50711, "H", 1, 1, False),  # CFALayout
        (50713, "H", 2, (1, 1), False),
        (50714, "2I", 1, (0, 1), False),  # BlackLevel
        (50717, "I", 1, 4095, False),  # WhiteLevel
        (50719, "H", 2, (0, 0), False),  # DefaultCropOrigin
        (50720, "H", 2, (width, height), False),  # DefaultCropSize
        (50721, "2i", 9, matrix, False),  # ColorMatrix1
        (50728, "2I", 3, (1, 1, 1, 1, 1, 1), False),  # AsShotNeutral
        (50778, "H", 1, 21, False),  # CalibrationIlluminant1: D65
        (50829, "I", 4, (0, 0, height, width), False),  # ActiveArea
    ]
    tifffile.imwrite(path, pixels, photometric=32803, metadata=None, extratags=tags)


@pytest.fixture(scope="module")
def real_rawpy():
    try:
        import rawpy
    except (ImportError, OSError) as error:
        # Includes Windows Smart App Control blocking the unsigned LibRaw DLL.
        pytest.skip(f"Optional rawpy is required for real synthetic DNG checks: {error}")
    return rawpy


def test_real_generic_dng_decode_precision_dimensions_and_monotonicity(tmp_path, real_rawpy):
    means = []
    for index, value in enumerate((128, 512, 1024)):
        source = tmp_path / f"synthetic{index}.dng"
        write_synthetic_dng(source, value)
        before = hashlib.sha256(source.read_bytes()).digest()
        pixels = decode_raw(source, RawSettings())
        assert pixels.shape == (48, 64, 3)
        assert pixels.dtype == np.uint16
        assert np.any(pixels > 0)
        means.append(float(pixels.mean()))
        assert before == hashlib.sha256(source.read_bytes()).digest()
    assert means[0] < means[1] < means[2]
    assert means[-1] < 65535


def test_real_dng_import_analysis_and_exact_zero_strength_tiff_export(tmp_path, real_rawpy):
    source = tmp_path / "photos"
    source.mkdir()
    for index, value in enumerate((256, 512, 256, 512, 256)):
        write_synthetic_dng(source / f"frame{index}.dng", value)
    settings = RawSettings(white_balance=(1.5, 1, 1.2, 1), white_balance_source="custom")
    sequence = scan(source, PreviewCache(tmp_path / "cache", settings), Event(), raw_settings=settings)
    assert len(sequence.frames) == 5
    assert not sequence.warnings
    assert sequence.sizes == [(64, 48)] * 5
    hashes = [hashlib.sha256(Path(path).read_bytes()).digest() for path in sequence.frames]
    analysis = analyze_sequence(sequence.frames, Event(), raw_settings=settings)
    assert all(not frame.error for frame in analysis.frames)
    assert analysis.frames[0].brightness < analysis.frames[1].brightness
    assert analysis.matches_sources(sequence.frames, settings)
    different = RawSettings(white_balance=(2, 1, 1.2, 1), white_balance_source="custom")
    assert not analysis.matches_sources(sequence.frames, different)
    assert PreviewCache(tmp_path / "cache", different).path(Path(sequence.frames[0])) != (
        PreviewCache(tmp_path / "cache", settings).path(Path(sequence.frames[0])))
    result = export_sequence(sequence.frames, analysis, DeflickerSettings(strength=0),
        tmp_path / "corrected", ExportSettings(), Event(), raw_settings=settings)
    manifest = json.loads(Path(result.manifest).read_text(encoding="utf-8"))
    assert manifest["raw_settings"] == settings.to_dict()
    assert manifest["raw_settings_key"] == analysis.raw_settings_key
    assert result.count == 5
    for index, (original, output) in enumerate(zip(sequence.frames, result.paths)):
        assert Path(output).name == f"frame{index + 1:06d}.tif"
        expected = decode_raw(original, settings)
        actual = tifffile.imread(output)
        assert actual.shape == expected.shape and actual.dtype == np.uint16
        np.testing.assert_array_equal(actual, expected)
    assert hashes == [hashlib.sha256(Path(path).read_bytes()).digest() for path in sequence.frames]
