import hashlib
import json
from pathlib import Path
from threading import Event

import numpy as np
from PIL import Image
import pytest
import tifffile

from astrolapse.core.luminance_analyzer import (
    Analysis, FrameStatistics, analyze_sequence, load_luminance,
    measure_luminance, smooth_brightness, srgb_to_linear,
)
from astrolapse.core.project_manager import load_project, save_project
from astrolapse.core.sequence_manager import Cancelled, Sequence


def test_linear_light_and_robust_statistic():
    assert srgb_to_linear([0, 0.04045, 1]) == pytest.approx([0, 0.04045 / 12.92, 1])
    sky = np.full((100, 100), 0.002)
    sky[:3] = 1  # Sparse stars or a bright moving object should not dominate.
    stats = measure_luminance(sky)
    assert stats.brightness == pytest.approx(0.002)
    assert stats.mean > 10 * stats.brightness
    assert stats.clipped_fraction == pytest.approx(0.03)
    black = measure_luminance(np.zeros((20, 20)))
    assert black.brightness > 0 and np.isfinite(black.brightness)
    assert black.dark_fraction == 1
    for bad in ([], [np.nan], [-0.1], [1.1]):
        with pytest.raises(ValueError):
            measure_luminance(bad)


@pytest.mark.parametrize("rgb", [False, True])
def test_16bit_precision_and_bounded_sampling(tmp_path, rgb):
    shape = (600, 800, 3) if rgb else (600, 800)
    path = tmp_path / "dark.tif"
    tifffile.imwrite(path, np.full(shape, 32, dtype=np.uint16),
                     photometric="rgb" if rgb else "minisblack")
    luminance = load_luminance(path, max_side=64)
    assert luminance.shape == (64, 64)
    assert np.mean(luminance) == pytest.approx((32 / 65535) / 12.92)
    assert np.mean(luminance) > 0  # Converting to 8-bit first would lose this signal.


def test_jpeg_png_tiff_consistency_and_formats(tmp_path):
    expected = float(srgb_to_linear(80 / 255))
    for suffix in ("jpg", "png", "tif"):
        path = tmp_path / f"gray.{suffix}"
        Image.new("RGB", (80, 40), (80, 80, 80)).save(path)
        assert measure_luminance(load_luminance(path)).brightness == pytest.approx(expected)
    path = tmp_path / "white.tif"
    tifffile.imwrite(path, np.zeros((20, 20), dtype=np.uint16), photometric="miniswhite")
    assert np.allclose(load_luminance(path), 1)
    path = tmp_path / "planar.tif"
    tifffile.imwrite(path, np.full((3, 10, 20), 80, dtype=np.uint8),
                     photometric="rgb", planarconfig="separate")
    assert np.mean(load_luminance(path)) == pytest.approx(expected)
    path = tmp_path / "alpha.png"
    Image.new("RGBA", (20, 20)).save(path)
    with pytest.raises(ValueError, match="opaque"):
        load_luminance(path)


def test_smoothing_constant_flicker_ramp_outlier_and_missing():
    assert smooth_brightness([0.02] * 40) == pytest.approx([0.02] * 40)
    flicker = 0.02 * 2.0 ** np.tile([-0.4, 0.4], 60)
    target = np.asarray(smooth_brightness(flicker.tolist(), 21))
    assert np.std(np.log2(target[10:-10])) < 0.05 * np.std(np.log2(flicker[10:-10]))
    ramp = 2.0 ** np.linspace(-12, -3, 80)
    assert smooth_brightness(ramp.tolist()) == pytest.approx(ramp, rel=1e-8)
    outlier = [0.01] * 61
    outlier[30] = 0.8
    assert smooth_brightness(outlier)[30] == pytest.approx(0.01, rel=0.01)
    target = smooth_brightness([0.01, 0.01, None, 0.5, 0.5])
    assert target == pytest.approx([0.01, 0.01, None, 0.5, 0.5])
    assert smooth_brightness([None, 0, None])[1] > 0
    assert smooth_brightness([]) == []
    assert smooth_brightness([None]) == [None]
    for window in (0, 2, 4, 503, 3.0, True):
        with pytest.raises(ValueError):
            smooth_brightness([0.1], window)


def test_sequence_errors_order_source_preservation_and_cancellation(tmp_path):
    paths = [tmp_path / name for name in ("2.jpg", "broken.png", "1.tif", "missing.jpg")]
    Image.new("RGB", (40, 20), (90, 90, 90)).save(paths[0])
    paths[1].write_bytes(b"broken")
    tifffile.imwrite(paths[2], np.full((20, 20), 1024, dtype=np.uint16))
    hashes = [hashlib.sha256(p.read_bytes()).digest() for p in paths[:3]]
    progress = []
    result = analyze_sequence(paths, Event(), lambda *args: progress.append(args))
    assert len(result.frames) == 4
    assert progress[-1][:2] == (4, 4)
    assert [bool(frame.error) for frame in result.frames] == [False, True, False, True]
    assert result.target[1] is None and result.target[3] is None
    assert result.frames[0].brightness > result.frames[2].brightness
    assert hashes == [hashlib.sha256(p.read_bytes()).digest() for p in paths[:3]]
    assert result.matches_sources(paths)
    cancel = Event()
    with pytest.raises(Cancelled):
        analyze_sequence(paths, cancel, lambda *args: cancel.set())
    with pytest.raises(Cancelled):
        analyze_sequence(paths, cancel)


def test_analysis_persistence_and_stale_sources(tmp_path):
    path = tmp_path / "1.png"
    Image.new("RGB", (20, 20), (30, 30, 30)).save(path)
    frames = [str(path), str(tmp_path / "missing.jpg")]
    sequence = Sequence(str(tmp_path), frames)
    sequence.analysis = analyze_sequence(frames, Event(), window=9)
    sequence.smoothing_window = 9
    project = tmp_path / "test.astrolapse"
    save_project(project, sequence, 1)
    restored, current = load_project(project)
    assert current == 1
    assert restored.analysis.to_dict() == sequence.analysis.to_dict()
    assert restored.smoothing_window == 9
    Image.new("RGB", (30, 30)).save(path)
    restored, _ = load_project(project)
    assert restored.analysis is None
    assert "discarded" in restored.warnings[0]
    data = json.loads(project.read_text())
    data["analysis"]["frames"][0]["brightness"] = float("nan")
    project.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="statistics"):
        load_project(project)


def test_legacy_project_and_invalid_analysis(tmp_path):
    project = tmp_path / "old.astrolapse"
    project.write_text(json.dumps({"schema_version": 1, "folder": ".", "frames": ["1.jpg"]}))
    sequence, _ = load_project(project)
    assert sequence.analysis is None and sequence.smoothing_window == 21
    for data in ([], {}, {"version": 8},
                 {"version": 1, "window": 21, "frames": [], "target": [], "signatures": []}):
        with pytest.raises(ValueError):
            Analysis.from_dict(data, 1)
