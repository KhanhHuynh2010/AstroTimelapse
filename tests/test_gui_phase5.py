import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
from threading import Event, get_ident
import time
from types import SimpleNamespace

import numpy as np
from PIL import Image
import pytest
from PySide6.QtWidgets import QApplication

from astrolapse.core.raw_decoder import RawSettings
from astrolapse.core.project_manager import load_project
from astrolapse.gui.main_window import MainWindow
from astrolapse.gui.raw_dialog import RawSettingsDialog


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def wait_until(app, condition):
    deadline = time.monotonic() + 15
    while not condition():
        app.processEvents()
        if time.monotonic() > deadline:
            raise AssertionError("RAW GUI operation timed out")
        time.sleep(0.005)
    app.processEvents()


def fake_decoder(monkeypatch, calls, gate=None):
    import astrolapse.core.raw_decoder as raw
    import astrolapse.core.image_loader as loader
    import astrolapse.core.luminance_analyzer as analyzer
    import astrolapse.core.deflicker_engine as deflicker

    import astrolapse.core.sequence_manager as sequences
    # The decoder is mocked, so real rawpy availability must not matter.
    monkeypatch.setattr(sequences, "rawpy_unavailable_reason", lambda: None)

    def decode(path, settings=None, cancel=None, half_size=False):
        settings = settings or RawSettings()
        calls.append((str(path), settings, get_ident()))
        if gate:
            gate[0].set()
            if not gate[1].wait(5):
                raise RuntimeError("RAW GUI decode gate timed out")
        value = round(2000 * settings.white_balance[0])
        return np.full((20, 40, 3), value, dtype=np.uint16)

    # Modules may bind the source decoder directly or access its owning module.
    for module in (raw, loader, analyzer, deflicker):
        if hasattr(module, "decode_raw"):
            monkeypatch.setattr(module, "decode_raw", decode)


def raw_source(tmp_path):
    source = tmp_path / "photos"
    source.mkdir()
    for index in range(3):
        (source / f"frame{index}.arw").write_bytes(b"synthetic RAW decoder fixture")
    return source


def test_raw_settings_dialog_fields_and_explicit_backend(app):
    settings = RawSettings(white_balance=(2.0, 1.0, 1.5, 1.0), white_balance_source="custom")
    dialog = RawSettingsDialog(settings)
    assert dialog.settings() == settings
    assert dialog.gains_widget.isEnabled()
    assert not dialog.pp3_path.isEnabled()
    dialog.backend.setCurrentIndex(dialog.backend.findData("rawtherapee"))
    assert not dialog.gains_widget.isEnabled()
    assert dialog.pp3_path.isEnabled() and dialog.rawtherapee_path.isEnabled()
    assert "not calibrated" in dialog.gain_note.text()
    dialog.reject()


def test_raw_import_analysis_settings_rescan_and_project_restore(app, tmp_path, monkeypatch):
    calls = []
    fake_decoder(monkeypatch, calls)
    source = raw_source(tmp_path)
    settings = RawSettings(white_balance=(2.0, 1.0, 1.5, 1.0), white_balance_source="custom")
    window = MainWindow(tmp_path / "cache")
    window.show()
    window.apply_raw_settings(settings)
    assert window.raw_settings == settings
    window.start_import(source)
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    assert len(window.sequence.frames) == 3
    assert not window.sequence.warnings
    assert window.sequence.raw_settings == settings
    assert window.cache.raw_settings == settings
    assert not window.viewer.image.isNull()
    assert calls and all(thread != get_ident() for _, _, thread in calls)
    assert all(passed == settings for _, passed, _ in calls)
    window.start_analysis()
    wait_until(app, lambda: window.analysis_worker is None and window.preview_worker is None)
    assert window.sequence.analysis.matches_sources(window.sequence.frames, raw_settings=settings)
    project = tmp_path / "raw.astrolapse"
    window.project_path = project
    assert window.save()
    changed = RawSettings(white_balance=(3.0, 1.0, 1.5, 1.0), white_balance_source="custom")
    window.apply_raw_settings(changed)
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    assert window.sequence.analysis is None
    assert window.raw_settings == changed and window.cache.raw_settings == changed
    assert window.project_path == project and window.dirty
    restored, current = load_project(project)
    window.start_import(Path(restored.folder), restored.frames, current, project,
        restored.analysis, restored.smoothing_window, restored.warnings,
        restored.deflicker_settings, restored.export_settings, restored.video_settings,
        restored.raw_settings)
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    assert window.raw_settings == settings
    assert window.sequence.analysis is not None and not window.dirty
    window.close()


def test_cancel_raw_settings_rescan_retains_previous_session(app, tmp_path, monkeypatch):
    calls = []
    fake_decoder(monkeypatch, calls)
    window = MainWindow(tmp_path / "cache")
    window.start_import(raw_source(tmp_path))
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    window.start_analysis()
    wait_until(app, lambda: window.analysis_worker is None and window.preview_worker is None)
    previous, previous_cache = window.sequence, window.cache
    window.dirty = False
    entered, release = Event(), Event()
    fake_decoder(monkeypatch, calls, (entered, release))
    try:
        window.apply_raw_settings(RawSettings(white_balance=(4.0, 1.0, 1.0, 1.0), white_balance_source="custom"))
        wait_until(app, entered.is_set)
        assert not window.raw_action.isEnabled()
        window.cancel_import()
    finally:
        release.set()
    wait_until(app, lambda: window.import_worker is None)
    assert window.sequence is previous and window.cache is previous_cache
    assert window.raw_settings == previous.raw_settings
    assert previous.analysis is not None and not window.dirty
    assert window.raw_action.isEnabled()
    window.close()


def test_raw_settings_keep_nonraw_analysis(app, tmp_path):
    source = tmp_path / "photos"
    source.mkdir()
    Image.new("RGB", (40, 20), (70, 70, 70)).save(source / "1.png")
    window = MainWindow(tmp_path / "cache")
    window.start_import(source)
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    window.start_analysis()
    wait_until(app, lambda: window.analysis_worker is None and window.preview_worker is None)
    previous = window.sequence.analysis
    settings = RawSettings(white_balance=(2.0, 1.0, 2.0, 1.0), white_balance_source="custom")
    window.apply_raw_settings(settings)
    assert window.sequence.analysis is previous
    assert window.sequence.raw_settings == settings and window.dirty
    window.dirty = False
    window.close()


def test_raw_export_and_video_workers_forward_fixed_settings(app, tmp_path, monkeypatch):
    calls = []
    fake_decoder(monkeypatch, calls)
    window = MainWindow(tmp_path / "cache")
    settings = RawSettings(white_balance=(2.5, 1.0, 1.5, 1.0), white_balance_source="custom")
    window.start_import(raw_source(tmp_path), raw_settings=settings)
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    window.start_analysis()
    wait_until(app, lambda: window.analysis_worker is None and window.preview_worker is None)
    captured = []

    def export(paths, analysis, deflicker, destination, output, cancel, progress, *, raw_settings):
        captured.append(("images", raw_settings))
        return SimpleNamespace(count=len(paths))

    def render(paths, analysis, deflicker, destination, output, cancel, progress, *, raw_settings):
        captured.append(("video", raw_settings))
        return SimpleNamespace(path=str(destination), encoder="libx264", frame_count=len(paths), warnings=[])

    monkeypatch.setattr("astrolapse.gui.main_window.export_sequence", export)
    monkeypatch.setattr("astrolapse.gui.main_window.render_video", render)
    window.start_export(tmp_path / "corrected")
    wait_until(app, lambda: window.export_worker is None)
    window.start_video_render(tmp_path / "timelapse.mp4")
    wait_until(app, lambda: window.video_worker is None)
    assert captured == [("images", settings), ("video", settings)]
    window.dirty = False
    window.close()


def test_corrected_raw_preview_rejects_profile_fingerprint_change(app, tmp_path, monkeypatch):
    calls = []
    fake_decoder(monkeypatch, calls)
    window = MainWindow(tmp_path / "cache")
    window.start_import(raw_source(tmp_path))
    wait_until(app, lambda: window.import_worker is None and window.preview_worker is None)
    window.start_analysis()
    wait_until(app, lambda: window.analysis_worker is None and window.preview_worker is None)
    assert window.sequence.analysis.raw_settings_key == window.cache.raw_settings.cache_key()
    decoded_before = len(calls)
    # Simulate editing the external PP3 at the same configured path. Its content
    # fingerprint changes even though immutable setting fields and sources do not.
    monkeypatch.setattr(RawSettings, "cache_key", lambda self: "changed-profile-fingerprint")
    window.deflicker.mode.setCurrentIndex(1)
    wait_until(app, lambda: window.preview_worker is None)
    assert "RAW processing profile changed; analyze again" in window.viewer.text()
    assert len(calls) == decoded_before
    window.dirty = False
    window.close()
