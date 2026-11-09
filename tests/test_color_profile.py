"""sRGB ICC acceptance (Lightroom/Photoshop exports) and rejection of other profiles."""
from pathlib import Path
import struct
from threading import Event

import numpy as np
from PIL import Image, ImageCms
import pytest
import tifffile

from astrolapse.core.color_profile import check_icc, srgb_profile_problem
from astrolapse.core.deflicker_engine import DeflickerSettings, load_source
from astrolapse.core.luminance_analyzer import analyze_sequence
from astrolapse.export.image_exporter import ExportSettings, export_sequence

SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def swapped_primaries(icc):
    """Exchange the red and green colorant tags: a valid RGB profile that is not sRGB."""
    data = bytearray(icc)
    count = struct.unpack(">I", data[128:132])[0]
    tags = {}
    for index in range(count):
        signature, offset, size = struct.unpack(">4sII", data[132 + 12 * index:144 + 12 * index])
        tags[signature] = (offset, size)
    (red, size), (green, _) = tags[b"rXYZ"], tags[b"gXYZ"]
    data[red:red + size], data[green:green + size] = data[green:green + size], data[red:red + size]
    return bytes(data)


def test_profile_measurement_accepts_srgb_and_rejects_others():
    assert srgb_profile_problem(SRGB) is None
    assert "differs from sRGB" in srgb_profile_problem(swapped_primaries(SRGB))
    assert srgb_profile_problem(b"garbage") == "it cannot be read"
    lab = ImageCms.ImageCmsProfile(ImageCms.createProfile("LAB")).tobytes()
    assert "not RGB" in srgb_profile_problem(lab)
    check_icc(None)
    check_icc(SRGB)
    with pytest.raises(ValueError, match="grayscale"):
        check_icc(SRGB, channels=1)


def test_srgb_tagged_jpeg_and_tiff_analyze_correct_and_keep_profile(tmp_path):
    source = tmp_path / "photos"
    source.mkdir()
    paths = []
    for index, level in enumerate((60, 90, 70)):
        path = source / f"lr{index}.jpg"
        Image.new("RGB", (24, 16), (level, level, level)).save(path, icc_profile=SRGB, quality=95)
        paths.append(path)
    tiff = source / "ps3.tif"
    tifffile.imwrite(tiff, np.full((16, 24, 3), 20000, np.uint16), photometric="rgb",
                     extratags=[(34675, "B", len(SRGB), SRGB, False)])
    paths.append(tiff)
    before = [path.read_bytes() for path in paths]
    analysis = analyze_sequence(paths, Event())
    assert all(not frame.error for frame in analysis.frames)
    assert load_source(paths[0]).icc_profile == SRGB and load_source(tiff).icc_profile == SRGB
    for settings, name in ((ExportSettings(), "frame000001.tif"), (ExportSettings("jpeg", 8), "frame000001.jpg")):
        result = export_sequence(paths, analysis, DeflickerSettings(), tmp_path / f"out-{settings.format}",
                                 settings, Event())
        output = Path(result.paths[0])
        assert output.name == name
        with Image.open(output) as image:
            assert image.info.get("icc_profile") == SRGB
        assert load_source(output).icc_profile == SRGB  # Exports can be processed again.
    assert [path.read_bytes() for path in paths] == before


def test_non_srgb_profiles_fail_at_analysis_with_reason(tmp_path):
    wide = tmp_path / "wide.jpg"
    Image.new("RGB", (8, 8), (50, 60, 70)).save(wide, icc_profile=swapped_primaries(SRGB))
    gray = tmp_path / "gray.jpg"
    Image.new("L", (8, 8), 50).save(gray, icc_profile=SRGB)
    tiff = tmp_path / "wide.tif"
    tifffile.imwrite(tiff, np.ones((4, 4, 3), np.uint16), photometric="rgb",
                     extratags=[(34675, "B", len(SRGB), swapped_primaries(SRGB), False)])
    analysis = analyze_sequence([wide, gray, tiff], Event())
    assert "is not sRGB" in analysis.frames[0].error and "differs from sRGB" in analysis.frames[0].error
    assert "grayscale" in analysis.frames[1].error
    assert "is not sRGB" in analysis.frames[2].error
    for path in (wide, gray, tiff):
        with pytest.raises(ValueError, match="ICC"):
            load_source(path)
