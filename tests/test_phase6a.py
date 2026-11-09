"""Phase 6a: fast RAW browsing, capture metadata and the revised brightness metric."""
import io
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from datetime import datetime
from pathlib import Path
from threading import Event
import time

import numpy as np
from PIL import Image
import pytest

from astrolapse.core import image_loader, raw_decoder
from astrolapse.core.frame_metadata import (
    FrameMetadata, capture_intervals, format_shutter, read_metadata,
)
from astrolapse.core.luminance_analyzer import (
    METRIC_VERSION, Analysis, analyze_sequence, measure_luminance, srgb_to_linear,
)
from astrolapse.core.sequence_manager import PreviewCache, scan

ARW_DIR = os.environ.get("ASTROLAPSE_ARW_DIR")


def test_brightness_ignores_black_pixel_count_and_tracks_exposure():
    rng = np.random.default_rng(0)
    sky = srgb_to_linear(rng.integers(10, 60, 200_000) / 255)
    reference = np.log2(measure_luminance(sky).brightness)
    for black in (0.05, 0.12, 0.20, 0.40):
        frame = sky.copy()
        frame[:int(black * frame.size)] = 0
        # Version 1 moved by 3.5 EV between 5% and 20% black pixels.
        assert np.log2(measure_luminance(frame).brightness) == pytest.approx(reference, abs=0.05)
    brighter = np.clip(sky * 2 ** 0.3, 0, 1)
    measured = np.log2(measure_luminance(brighter).brightness) - reference
    assert measured == pytest.approx(0.3, abs=0.02)


def test_brightness_excludes_clipping_and_handles_empty_signal():
    frame = np.full(10_000, 0.05)
    frame[:3000] = 1.0
    assert measure_luminance(frame).brightness == pytest.approx(0.05)
    black = measure_luminance(np.zeros(400))
    assert black.dark_fraction == 1 and 0 < black.brightness < 1e-3
    white = measure_luminance(np.ones(400))
    assert white.clipped_fraction == 1 and white.brightness == pytest.approx(1)


@pytest.mark.parametrize("version", [1, 2])
def test_older_metric_analysis_loads_but_never_matches_sources(tmp_path, version):
    path = tmp_path / "a.jpg"
    Image.new("RGB", (8, 8), (90, 90, 90)).save(path)
    current = analyze_sequence([path], Event())
    assert METRIC_VERSION == 3
    assert current.metric_version == METRIC_VERSION and current.matches_sources([path])
    data = current.to_dict()
    assert data["version"] == METRIC_VERSION
    data["version"] = version
    old = Analysis.from_dict(data, 1)
    assert old.metric_version == version and not old.matches_sources([path])


def test_jpeg_metadata_intervals_and_formatting(tmp_path):
    paths = []
    for index, second in enumerate((0, 16, 33)):
        image = Image.new("RGB", (8, 8))
        exif = Image.Exif()
        exif[272] = "Test camera"
        nested = exif.get_ifd(34665)
        nested[34855] = 3200
        nested[33434] = 15.0
        nested[33437] = 0.0  # Manual lens: no aperture reported.
        nested[36867] = f"2026:03:15 21:00:{second:02d}"
        path = tmp_path / f"f{index}.jpg"
        image.save(path, exif=exif)
        paths.append(path)
    metadata = [read_metadata(path) for path in paths]
    assert metadata[0] == FrameMetadata(3200, 15.0, None, datetime(2026, 3, 15, 21), "Test camera")
    assert capture_intervals(metadata) == [None, 16, 17]
    assert read_metadata(tmp_path / "missing.jpg") == FrameMetadata()
    assert format_shutter(15) == "15s" and format_shutter(1 / 250) == "1/250"
    assert format_shutter(None) == "n/a"


class FakeRaw:
    def __init__(self, flip):
        self.sizes = type("Sizes", (), {"width": 60, "height": 40, "flip": flip})()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def extract_thumb(self):
        stream = io.BytesIO()
        Image.new("RGB", (900, 600), (200, 10, 10)).save(stream, "JPEG")
        return type("Thumb", (), {"format": "jpeg", "data": stream.getvalue()})()


def fake_rawpy(flip):
    return type("rawpy", (), {"imread": staticmethod(lambda path: FakeRaw(flip)),
                              "ThumbFormat": type("ThumbFormat", (), {"JPEG": "jpeg"})})


@pytest.mark.parametrize("flip, size, dims", [(0, (900, 600), (60, 40)), (6, (600, 900), (40, 60))])
def test_raw_preview_uses_embedded_jpeg_without_decoding(tmp_path, monkeypatch, flip, size, dims):
    source = tmp_path / "frame.arw"
    source.write_bytes(b"mock RAW")
    monkeypatch.setattr(raw_decoder, "_rawpy_module", lambda: fake_rawpy(flip))

    def no_decode(*args, **kwargs):
        raise AssertionError("browsing must not develop the RAW")

    monkeypatch.setattr(image_loader, "decode_raw", no_decode)
    preview = image_loader.load_preview(source, size=(2000, 2000))
    assert preview.size == size and preview.info["embedded_preview"] is True
    assert preview.info["source_size"] == dims
    assert image_loader.dimensions(source) == dims
    sequence = scan(tmp_path, PreviewCache(tmp_path / "cache"), Event())
    assert sequence.sizes == [dims] and len(sequence.metadata) == 1


def test_raw_preview_falls_back_to_decoder_without_embedded_jpeg(tmp_path, monkeypatch):
    source = tmp_path / "frame.arw"
    source.write_bytes(b"not a real RAW container")
    monkeypatch.setattr(image_loader, "decode_raw",
                        lambda *args, **kwargs: np.full((20, 30, 3), 65535, dtype=np.uint16))
    preview = image_loader.load_preview(source)
    assert preview.info["embedded_preview"] is False and preview.info["source_size"] == (30, 20)
    assert preview.getpixel((0, 0)) == (255, 255, 255)


def test_frame_table_shows_metadata_and_navigates(tmp_path):
    from PySide6.QtWidgets import QApplication
    from astrolapse.gui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    for index in range(4):
        image = Image.new("RGB", (16, 12), (40 + 20 * index,) * 3)
        exif = Image.Exif()
        exif.get_ifd(34665)[34855] = 800
        image.save(tmp_path / f"img{index}.jpg", exif=exif)
    window = MainWindow(tmp_path / "cache")
    window.start_import(tmp_path)
    end = time.monotonic() + 15
    while window.import_worker is not None or window.preview_worker is not None:
        app.processEvents()
        assert time.monotonic() < end
        time.sleep(0.005)
    table = window.frame_table
    assert table.rowCount() == 4
    assert table.item(2, 1).text() == "img2.jpg" and table.item(2, 2).text() == "800"
    assert table.item(2, 3).text() == "n/a"
    table.setCurrentCell(3, 0)
    assert window.current == 3 and window.slider.value() == 3
    window.navigate(1)
    assert table.currentRow() == 1
    window.dirty = False
    window.close()


@pytest.mark.skipif(not ARW_DIR, reason="Set ASTROLAPSE_ARW_DIR to a folder of real camera RAW files")
def test_real_camera_raw_browsing_and_half_size_analysis():
    """Optional check on user-supplied files; it does not establish camera support."""
    paths = sorted(Path(ARW_DIR).glob("*.[aA][rR][wW]"))[:3]
    assert paths, "No ARW files found"
    for path in paths:
        before = path.stat()
        preview = image_loader.load_preview(path)
        assert preview.info["embedded_preview"] is True
        meta = read_metadata(path)
        assert meta.iso and meta.exposure_time and meta.captured
        full = raw_decoder.decode_raw(path)
        assert image_loader.dimensions(path) == (full.shape[1], full.shape[0])
        after = path.stat()
        assert (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns)
    analysis = analyze_sequence(paths, Event())
    assert all(not frame.error for frame in analysis.frames)


class FakeWbRaw(FakeRaw):
    camera_whitebalance = [2456.0, 1024.0, 1956.0, 1024.0]

    def postprocess(self, **kwargs):
        self.parameters = kwargs
        FakeWbRaw.last = kwargs
        return np.full((4, 6, 3), 1000, dtype=np.uint16)


def fake_wb_rawpy(raw_class=FakeWbRaw):
    module = fake_rawpy(0)
    module.imread = staticmethod(lambda path: raw_class(0))
    module.ColorSpace = type("ColorSpace", (), {"sRGB": "srgb"})
    return module


def test_as_shot_white_balance_is_locked_from_first_readable_raw(tmp_path, monkeypatch):
    monkeypatch.setattr(raw_decoder, "_rawpy_module", fake_wb_rawpy)
    paths = [tmp_path / "a.jpg", tmp_path / "DSC001.ARW", tmp_path / "DSC002.ARW"]
    settings, warning = raw_decoder.resolve_white_balance(raw_decoder.RawSettings(), paths)
    assert warning is None and settings.white_balance_reference == "DSC001.ARW"
    assert settings.white_balance == pytest.approx((2456 / 1024, 1, 1956 / 1024, 1))
    assert settings.white_balance_resolved
    # Non-RAW sequences and custom gains are left untouched.
    assert raw_decoder.resolve_white_balance(raw_decoder.RawSettings(), paths[:1]) == (
        raw_decoder.RawSettings(), None)
    custom = raw_decoder.RawSettings(white_balance=(2, 1, 1, 1), white_balance_source="custom")
    assert raw_decoder.resolve_white_balance(custom, paths) == (custom, None)


def test_unreadable_as_shot_white_balance_warns_and_stays_unresolved(tmp_path, monkeypatch):
    class NoWb(FakeWbRaw):
        camera_whitebalance = [0.0, 0.0, 0.0, 0.0]

    monkeypatch.setattr(raw_decoder, "_rawpy_module", lambda: fake_wb_rawpy(NoWb))
    settings, warning = raw_decoder.resolve_white_balance(raw_decoder.RawSettings(), [tmp_path / "x.arw"])
    assert "could not be read" in warning and not settings.white_balance_resolved


def test_unresolved_single_file_decode_uses_that_files_as_shot_gains(tmp_path, monkeypatch):
    source = tmp_path / "one.arw"
    source.write_bytes(b"mock RAW")
    monkeypatch.setattr(raw_decoder.importlib, "import_module", lambda name: fake_wb_rawpy())
    raw_decoder.decode_raw(source)
    assert FakeWbRaw.last["user_wb"] == pytest.approx([2456 / 1024, 1, 1956 / 1024, 1])
    assert FakeWbRaw.last["use_camera_wb"] is False


def test_legacy_settings_keep_custom_gains_and_fingerprint():
    import hashlib
    import json
    legacy = {"backend": "rawpy", "rawtherapee_path": "", "pp3_path": "", "white_balance": [2.0, 1.0, 1.5, 1.0]}
    settings = raw_decoder.RawSettings.from_dict(legacy)
    assert settings.white_balance_source == "custom" and settings.white_balance == (2, 1, 1.5, 1)
    old_key = hashlib.sha256(json.dumps({"pipeline_version": 1, **legacy}, sort_keys=True,
                                        separators=(",", ":")).encode()).hexdigest()
    assert settings.cache_key() == old_key
    assert raw_decoder.RawSettings.from_dict({}).white_balance_source == "first_frame"


def test_raw_dialog_as_shot_mode_keeps_locked_gains():
    from PySide6.QtWidgets import QApplication
    from astrolapse.gui.raw_dialog import RawSettingsDialog

    QApplication.instance() or QApplication([])
    locked = raw_decoder.RawSettings(white_balance=(2.4, 1, 1.9, 1), white_balance_reference="DSC1.ARW")
    dialog = RawSettingsDialog(locked)
    assert not dialog.gains_widget.isEnabled() and dialog.settings() == locked
    dialog.wb_source.setCurrentIndex(dialog.wb_source.findData("custom"))
    assert dialog.gains_widget.isEnabled()
    assert dialog.settings() == raw_decoder.RawSettings(white_balance=(2.4, 1, 1.9, 1),
                                                        white_balance_source="custom")


@pytest.mark.skipif(not ARW_DIR, reason="Set ASTROLAPSE_ARW_DIR to a folder of real camera RAW files")
def test_real_camera_raw_as_shot_development_is_not_green(tmp_path):
    paths = sorted(Path(ARW_DIR).glob("*.[aA][rR][wW]"))[:2]
    settings, warning = raw_decoder.resolve_white_balance(raw_decoder.RawSettings(), paths)
    assert warning is None and settings.white_balance_reference == paths[0].name
    means = raw_decoder.decode_raw(paths[1], settings, half_size=True).reshape(-1, 3).mean(axis=0)
    unit = raw_decoder.decode_raw(paths[1], raw_decoder.RawSettings(white_balance_source="custom"),
                                  half_size=True).reshape(-1, 3).mean(axis=0)
    green_dominance = means[1] / max(means[0], means[2])
    assert green_dominance < 1.25 < unit[1] / max(unit[0], unit[2])


def test_blocked_raw_decoder_is_explained_at_import_and_decode(tmp_path, monkeypatch):
    message = "DLL load failed while importing _rawpy: An Application Control policy has blocked this file."

    def blocked(name):
        raise ImportError(message)

    monkeypatch.setattr(raw_decoder.importlib, "import_module", blocked)
    assert "Smart App Control" in raw_decoder.rawpy_unavailable_reason()
    source = tmp_path / "DSC1.ARW"
    source.write_bytes(b"mock RAW")
    with pytest.raises(raw_decoder.RawDecodeError, match="Smart App Control"):
        raw_decoder.decode_raw(source)
    sequence = scan(tmp_path, PreviewCache(tmp_path / "cache"), Event())
    assert "Smart App Control" in sequence.warnings[0]
