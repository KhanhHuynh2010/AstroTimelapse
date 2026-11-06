import hashlib
import json
from pathlib import Path
from threading import Event

import numpy as np
from PIL import Image
import pytest
import tifffile

from astrolapse.core.deflicker_engine import DeflickerSettings
from astrolapse.core.luminance_analyzer import analyze_sequence
from astrolapse.core.sequence_manager import Cancelled
from astrolapse.export.image_exporter import ExportSettings, export_sequence


def _photos(tmp_path, values=(1024, 4096, 2048)):
    source = tmp_path / "photos"
    source.mkdir()
    paths = []
    for index, value in enumerate(values):
        path = source / f"frame{len(values) - index}.tif"
        tifffile.imwrite(path, np.full((24, 32, 3), value, dtype=np.uint16), photometric="rgb")
        paths.append(str(path))
    return paths, analyze_sequence(paths, Event())


def _hashes(paths):
    return [hashlib.sha256(Path(path).read_bytes()).hexdigest() for path in paths]


def _assert_clean(tmp_path, output):
    assert not output.exists()
    assert not list(tmp_path.glob(".astrolapse-export-*"))


def test_export_all_frames_order_precision_and_source_preservation(tmp_path):
    paths, analysis = _photos(tmp_path)
    before = _hashes(paths)
    progress = []
    output = tmp_path / "corrected"
    result = export_sequence(paths, analysis, DeflickerSettings(strength=0), output,
                             ExportSettings(), Event(), lambda *args: progress.append(args))
    assert result.count == 3
    assert [Path(path).name for path in result.paths] == [
        "frame000001.tif", "frame000002.tif", "frame000003.tif"]
    for index, value in enumerate((1024, 4096, 2048)):
        data = tifffile.imread(result.paths[index])
        assert data.shape == (24, 32, 3)
        assert data.dtype == np.uint16
        assert np.all(data == value)
    manifest = json.loads(Path(result.manifest).read_text(encoding="utf-8"))
    assert [frame["source"] for frame in manifest["frames"]] == paths
    assert [frame["ev_correction"] for frame in manifest["frames"]] == [0, 0, 0]
    assert progress[-1] == (3, 3, "frame000003.tif")
    assert before == _hashes(paths)
    assert not list(tmp_path.glob(".astrolapse-export-*"))


@pytest.mark.parametrize("format,bit_depth", [("jpeg", 8), ("tiff", 8), ("tiff", 16)])
def test_export_bit_depths_and_decode(tmp_path, format, bit_depth):
    source = tmp_path / "gray.png"
    Image.new("L", (43, 21), 80).save(source)
    paths = [str(source)]
    analysis = analyze_sequence(paths, Event())
    result = export_sequence(paths, analysis, DeflickerSettings(strength=0), tmp_path / "export",
                             ExportSettings(format, bit_depth), Event())
    if format == "jpeg":
        with Image.open(result.paths[0]) as image:
            assert image.size == (43, 21)
            assert image.mode == "L"
            assert image.getpixel((0, 0)) == 80
    else:
        pixels = tifffile.imread(result.paths[0])
        assert pixels.shape == (21, 43)
        assert pixels.dtype == (np.uint8 if bit_depth == 8 else np.uint16)
        assert np.all(pixels == (80 if bit_depth == 8 else 80 * 257))


def test_export_orientation_and_jpeg_exif(tmp_path):
    source = tmp_path / "oriented.jpg"
    exif = Image.Exif()
    exif[274] = 6
    exif[271] = "Synthetic Camera"
    Image.new("RGB", (40, 20), (60, 70, 80)).save(source, exif=exif)
    paths = [str(source)]
    analysis = analyze_sequence(paths, Event())
    result = export_sequence(paths, analysis, DeflickerSettings(strength=0), tmp_path / "export",
                             ExportSettings("jpeg", 8), Event())
    with Image.open(result.paths[0]) as image:
        assert image.size == (20, 40)
        assert image.getexif().get(274, 1) == 1
        assert image.getexif().get(271) == "Synthetic Camera"


def test_export_cancel_and_failure_cleanup(tmp_path, monkeypatch):
    import astrolapse.export.image_exporter as exporter

    paths, analysis = _photos(tmp_path)
    before = _hashes(paths)
    output = tmp_path / "corrected"
    cancel = Event()
    with pytest.raises(Cancelled):
        export_sequence(paths, analysis, DeflickerSettings(), output, ExportSettings(), cancel,
                        lambda *args: cancel.set())
    _assert_clean(tmp_path, output)
    with pytest.raises(Cancelled):
        export_sequence(paths, analysis, DeflickerSettings(), output, ExportSettings(), cancel)
    _assert_clean(tmp_path, output)
    original = exporter._write_image
    calls = []

    def fail_second(*args):
        calls.append(1)
        if len(calls) == 2:
            raise OSError("Synthetic disk failure")
        return original(*args)

    monkeypatch.setattr(exporter, "_write_image", fail_second)
    with pytest.raises(OSError, match="disk failure"):
        export_sequence(paths, analysis, DeflickerSettings(), output, ExportSettings(), Event())
    _assert_clean(tmp_path, output)
    assert before == _hashes(paths)


def test_export_rejects_stale_missing_failed_and_unanalyzed(tmp_path):
    paths, analysis = _photos(tmp_path)
    output = tmp_path / "corrected"
    with pytest.raises(ValueError, match="Analyze"):
        export_sequence(paths, None, DeflickerSettings(), output, ExportSettings(), Event())
    Path(paths[1]).write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="changed"):
        export_sequence(paths, analysis, DeflickerSettings(), output, ExportSettings(), Event())
    analysis = analyze_sequence(paths, Event())
    with pytest.raises(ValueError, match="failed or missing"):
        export_sequence(paths, analysis, DeflickerSettings(), output, ExportSettings(), Event())
    Path(paths[1]).unlink()
    analysis = analyze_sequence(paths, Event())
    with pytest.raises(ValueError, match="failed or missing"):
        export_sequence(paths, analysis, DeflickerSettings(), output, ExportSettings(), Event())
    _assert_clean(tmp_path, output)


def test_export_existing_output_and_late_output_are_preserved(tmp_path):
    paths, analysis = _photos(tmp_path)
    output = tmp_path / "corrected"
    output.mkdir()
    sentinel = output / "keep.txt"
    sentinel.write_text("Keep me")
    with pytest.raises(FileExistsError):
        export_sequence(paths, analysis, DeflickerSettings(), output, ExportSettings(), Event())
    assert sentinel.read_text() == "Keep me"
    assert not list(output.glob("*.tif"))
    late = tmp_path / "late-output"

    def appear(done, total, filename):
        if done == total:
            late.mkdir()
            (late / "keep.txt").write_text("Created externally")

    with pytest.raises(FileExistsError, match="appeared"):
        export_sequence(paths, analysis, DeflickerSettings(), late, ExportSettings(), Event(), appear)
    assert (late / "keep.txt").read_text() == "Created externally"
    assert not list(tmp_path.glob(".astrolapse-export-*"))


def test_export_source_changed_during_decode_is_not_published(tmp_path, monkeypatch):
    import astrolapse.export.image_exporter as exporter

    paths, analysis = _photos(tmp_path)
    original = exporter.load_source

    def modified(path):
        decoded = original(path)
        tifffile.imwrite(path, np.zeros((40, 40, 3), dtype=np.uint16), photometric="rgb")
        return decoded

    monkeypatch.setattr(exporter, "load_source", modified)
    output = tmp_path / "corrected"
    with pytest.raises(ValueError, match="changed during export"):
        export_sequence(paths, analysis, DeflickerSettings(), output, ExportSettings(), Event())
    _assert_clean(tmp_path, output)


def test_export_settings_validation_and_empty_sequence(tmp_path):
    settings = ExportSettings()
    assert ExportSettings.from_dict(settings.to_dict()) == settings
    assert ExportSettings.from_dict({}) == settings
    for data in (None, [], {"format": "png"}, {"format": []}, {"bit_depth": True},
                 {"bit_depth": 12}, {"format": "jpeg", "bit_depth": 16},
                 {"jpeg_quality": 0}, {"jpeg_quality": 101}, {"jpeg_quality": 95.0},
                 {"unexpected": 1}):
        with pytest.raises(ValueError):
            ExportSettings.from_dict(data)
    with pytest.raises(ValueError, match="No source"):
        export_sequence([], None, DeflickerSettings(), tmp_path / "export", settings, Event())


@pytest.mark.parametrize("bit_depth", [8, 16])
def test_big_endian_export_conversion_and_rounding(tmp_path, bit_depth):
    from astrolapse.export.image_exporter import _convert_bit_depth

    pixels = np.array([[0, 128, 129, 32768, 65535]], dtype=">u2")
    converted = _convert_bit_depth(pixels, bit_depth)
    assert converted.dtype == (np.uint8 if bit_depth == 8 else np.uint16)
    expected = [[0, 0, 1, 128, 255]] if bit_depth == 8 else pixels
    np.testing.assert_array_equal(converted, expected)
