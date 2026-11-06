import hashlib
from pathlib import Path
from threading import Event

import numpy as np
import tifffile
from PIL import Image

from astrolapse.core.deflicker_engine import DeflickerSettings, load_source
from astrolapse.core.luminance_analyzer import analyze_sequence
from astrolapse.core.sequence_manager import PreviewCache, scan
from astrolapse.export.image_exporter import ExportSettings, export_sequence


def test_flicker_reduction_through_real_tiff_export(tmp_path):
    paths = []
    ramp_ev = np.linspace(-6.5, -5.5, 41)
    flicker_ev = np.where(np.arange(41) % 2, -0.35, 0.35)
    # Keep signal comfortably above black and below clipping to measure the
    # actual image pipeline rather than only the estimated corrected curve.
    for index, ev in enumerate(ramp_ev + flicker_ev):
        linear = 2.0 ** ev
        encoded = 1.055 * linear ** (1 / 2.4) - 0.055
        path = tmp_path / f"source{index:03}.tif"
        tifffile.imwrite(path, np.full((32, 64, 3), round(encoded * 65535), dtype=np.uint16),
                         photometric="rgb")
        paths.append(str(path))
    before_hashes = [hashlib.sha256(Path(path).read_bytes()).digest() for path in paths]
    analysis = analyze_sequence(paths, Event())
    output = tmp_path / "corrected"
    result = export_sequence(paths, analysis, DeflickerSettings(), output,
                             ExportSettings(), Event())
    assert result.count == len(paths)
    corrected = analyze_sequence(result.paths, Event())
    assert all(not frame.error for frame in corrected.frames)
    measured = np.log2([frame.brightness for frame in corrected.frames])
    original = np.log2([frame.brightness for frame in analysis.frames])
    center = slice(10, -10)
    residual_before = original[center] - ramp_ev[center]
    residual_after = measured[center] - ramp_ev[center]
    assert np.std(residual_after) < 0.08 * np.std(residual_before)
    # The natural one-EV ramp is retained by the exported pixels.
    assert abs(np.polyfit(np.arange(41)[center], measured[center], 1)[0] - 0.025) < 0.002
    for path in result.paths:
        pixels = tifffile.imread(path)
        assert pixels.shape == (32, 64, 3) and pixels.dtype == np.uint16
    after_hashes = [hashlib.sha256(Path(path).read_bytes()).digest() for path in paths]
    assert after_hashes == before_hashes


def test_600_mixed_frames_export_without_missing_or_reordering(tmp_path):
    source = tmp_path / "sources"
    source.mkdir()
    for index in range(600):
        if index % 2:
            tifffile.imwrite(source / f"frame{index}.tif",
                             np.full((16, 32), 32 + index * 50, dtype=np.uint16))
        else:
            Image.new("RGB", (32, 16), (index % 256, 50, 80)).save(source / f"frame{index}.jpg")
    sequence = scan(source, PreviewCache(tmp_path / "cache"), Event())
    before = [hashlib.sha256(Path(path).read_bytes()).digest() for path in sequence.frames]
    analysis = analyze_sequence(sequence.frames, Event())
    result = export_sequence(sequence.frames, analysis, DeflickerSettings(strength=0),
                             tmp_path / "corrected", ExportSettings(), Event())
    assert result.count == 600
    assert len(list((tmp_path / "corrected").glob("*.tif"))) == 600
    for index, (original, output) in enumerate(zip(sequence.frames, result.paths)):
        assert Path(original).stem == f"frame{index}"
        assert Path(output).name == f"frame{index + 1:06d}.tif"
        expected = load_source(original).pixels
        if expected.dtype == np.uint8:
            expected = expected.astype(np.uint16) * 257
        np.testing.assert_array_equal(tifffile.imread(output), expected)
    assert before == [hashlib.sha256(Path(path).read_bytes()).digest() for path in sequence.frames]
