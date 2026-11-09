import hashlib
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile

from astrolapse.core import raw_decoder as decoder
from astrolapse.core.sequence_manager import Cancelled


PROFILE = b"""[Version]
Version=352
[Exposure]
Auto=false
HistogramMatching=false
[White Balance]
Enabled=true
Setting=Custom
Temperature=5500
Green=1
Equal=1
[Color Management]
OutputProfile=RTv4_sRGB
[Crop]
Enabled=false
[Resize]
Enabled=false
"""


def test_settings_default_roundtrip_and_candidate_extensions():
    settings = decoder.RawSettings()
    assert decoder.RawSettings.from_dict({}) == settings
    assert decoder.RawSettings.from_dict(settings.to_dict()) == settings
    assert settings.white_balance == (1, 1, 1, 1)
    assert decoder.is_raw("test.ARW") and decoder.is_raw("source.DNG")
    assert not decoder.is_raw("photo.jpg") and not decoder.is_raw("photo.tiff")


@pytest.mark.parametrize("data", [None, [], {"backend": "auto"}, {"backend": []},
    {"rawtherapee_path": None}, {"pp3_path": "bad\0name"}, {"white_balance": "1;1;1;1"},
    {"white_balance": [1, 1, 1]}, {"white_balance": [1, 0, 1, 1]},
    {"white_balance": [1, True, 1, 1]}, {"white_balance": [1, float("nan"), 1, 1]},
    {"white_balance": [1, 1, 1, 33]}, {"extra": 1}])
def test_settings_validation(data):
    with pytest.raises(ValueError):
        decoder.RawSettings.from_dict(data)


def test_profile_content_changes_cache_key_without_changing_settings(tmp_path):
    path = tmp_path / "fixed.pp3"
    settings = decoder.RawSettings(backend="rawtherapee", pp3_path=str(path))
    missing = settings.cache_key()
    path.write_bytes(PROFILE)
    initial = settings.cache_key()
    assert len(initial) == 64 and initial != missing
    assert settings.cache_key() == initial
    path.write_bytes(PROFILE.replace(b"5500", b"6000"))
    assert settings.cache_key() != initial
    assert decoder.RawSettings(white_balance=(2, 1, 1.5, 1), white_balance_source="custom").cache_key() != decoder.RawSettings().cache_key()


def test_preview_does_not_cache_pixels_when_profile_changes_during_decode(tmp_path, monkeypatch):
    from PIL import Image
    from astrolapse.core import sequence_manager

    source, profile = tmp_path / "camera.arw", tmp_path / "fixed.pp3"
    source.write_bytes(b"mock RAW")
    profile.write_bytes(PROFILE)
    settings = decoder.RawSettings(backend="rawtherapee", pp3_path=str(profile))
    cache = sequence_manager.PreviewCache(tmp_path / "cache", settings)
    original_destination = cache.path(source)

    def changing_preview(*args, **kwargs):
        profile.write_bytes(PROFILE.replace(b"5500", b"6000"))
        image = Image.new("RGB", (30, 20))
        image.info["source_size"] = image.size
        return image

    monkeypatch.setattr(sequence_manager, "load_preview", changing_preview)
    with pytest.raises(ValueError, match="profile changed"):
        cache.get(source)
    assert not original_destination.exists()
    assert not list(cache.root.glob("*.tmp"))


def test_rawpy_explicit_processing_preserves_source_and_cancels(tmp_path, monkeypatch):
    source = tmp_path / "camera.arw"
    source.write_bytes(b"Synthetic RAW input for mocked decoder")
    before = hashlib.sha256(source.read_bytes()).digest()
    calls = []
    pixels = np.full((20, 30, 3), 1234, dtype=np.uint16)

    class Raw:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            calls.append("closed")

        def postprocess(self, **kwargs):
            calls.append(kwargs)
            return pixels

    fake = SimpleNamespace(imread=lambda path: Raw(), ColorSpace=SimpleNamespace(sRGB="srgb"))
    monkeypatch.setattr(decoder.importlib, "import_module", lambda name: fake)
    settings = decoder.RawSettings(white_balance=(2, 1, 1.5, 1), white_balance_source="custom")
    actual = decoder.decode_raw(source, settings)
    np.testing.assert_array_equal(actual, pixels)
    parameters = calls[0]
    assert parameters["output_bps"] == 16 and parameters["output_color"] == "srgb"
    assert parameters["gamma"] == (2.4, 12.92)
    assert parameters["user_wb"] == [2, 1, 1.5, 1]
    assert parameters["no_auto_bright"] and not parameters["use_camera_wb"]
    assert not parameters["use_auto_wb"] and parameters["adjust_maximum_thr"] == 0
    assert parameters["bright"] == parameters["exp_shift"] == 1
    assert parameters["half_size"] is False
    assert "user_flip" not in parameters  # Use decoder-provided source orientation.
    assert calls[-1] == "closed"
    assert before == hashlib.sha256(source.read_bytes()).digest()
    cancel = Event()
    cancel.set()
    with pytest.raises(Cancelled):
        decoder.decode_raw(source, cancel=cancel)


def test_optional_dependency_and_unsupported_decode_errors(tmp_path, monkeypatch):
    source = tmp_path / "camera.arw"
    source.write_bytes(b"invalid raw")

    def unavailable(name):
        raise ImportError("not installed")

    monkeypatch.setattr(decoder.importlib, "import_module", unavailable)
    with pytest.raises(decoder.RawDecodeError, match="unavailable"):
        decoder.decode_raw(source)
    assert decoder.raw_diagnostics()["rawpy_available"] is False

    def unsupported(path):
        raise RuntimeError("Unsupported variant")

    fake = SimpleNamespace(imread=unsupported, __version__="test", libraw_version=(0, 22, 2))
    monkeypatch.setattr(decoder.importlib, "import_module", lambda name: fake)
    with pytest.raises(decoder.RawDecodeError, match="Unsupported variant"):
        decoder.decode_raw(source)
    diagnostics = decoder.raw_diagnostics()
    assert diagnostics["rawpy_version"] == "test" and diagnostics["libraw_version"] == "0.22.2"
    assert "require validation" in diagnostics["message"]


def test_decode_rejects_missing_wrong_extension_and_invalid_rgb(tmp_path):
    with pytest.raises(decoder.RawDecodeError, match="does not exist"):
        decoder.decode_raw(tmp_path / "missing.arw")
    with pytest.raises(decoder.RawDecodeError, match="extension"):
        decoder.decode_raw(tmp_path / "photo.jpg")
    for pixels in (np.zeros((20, 30, 3), np.uint8), np.zeros((20, 30), np.uint16),
                   np.zeros((20, 30, 4), np.uint16), np.zeros((0, 30, 3), np.uint16)):
        with pytest.raises(decoder.RawDecodeError, match="16-bit"):
            decoder._validate_pixels(pixels)


@pytest.mark.parametrize("old,new", [(b"Auto=false", b"Auto=true"),
    (b"HistogramMatching=false", b"HistogramMatching=true"),
    (b"Setting=Custom", b"Setting=Camera"), (b"Temperature=5500", b"Temperature=nan"),
    (b"OutputProfile=RTv4_sRGB", b"OutputProfile=ProPhoto"),
    (b"[Crop]\nEnabled=false", b"[Crop]\nEnabled=true"),
    (b"[Resize]\nEnabled=false", b"[Resize]\nEnabled=true")])
def test_rawtherapee_requires_fixed_safe_profile(old, new):
    assert decoder._validated_profile(PROFILE) == PROFILE
    with pytest.raises(decoder.RawDecodeError, match="PP3"):
        decoder._validated_profile(PROFILE.replace(old, new))


def test_rawtherapee_rejects_legacy_custom_gamma_and_missing_fields():
    for extra in (b"Freegamma=true\n", b"Gammafree=BT709\n"):
        content = PROFILE.replace(b"OutputProfile=RTv4_sRGB\n", b"OutputProfile=RTv4_sRGB\n" + extra)
        with pytest.raises(decoder.RawDecodeError, match="PP3"):
            decoder._validated_profile(content)
    with pytest.raises(decoder.RawDecodeError, match="PP3"):
        decoder._validated_profile(b"[Exposure]\nAuto=false\n")


def test_rawtherapee_command_snapshot_output_and_cleanup(tmp_path, monkeypatch):
    source, profile = tmp_path / "camera.arw", tmp_path / "fixed.pp3"
    source.write_bytes(b"mock raw")
    profile.write_bytes(PROFILE)
    monkeypatch.setattr(decoder.shutil, "which", lambda value: str(tmp_path / "rawtherapee-cli.exe"))
    commands, directories = [], []

    class Process:
        returncode = 0

        def __init__(self, command, **options):
            commands.append((command, options))
            output = Path(command[command.index("-o") + 1])
            snapshot = Path(command[command.index("-p") + 1])
            directories.append(output.parent)
            assert snapshot.read_bytes() == PROFILE and snapshot != profile
            tifffile.imwrite(output, np.full((20, 30, 3), 2345, dtype=np.uint16), photometric="rgb")

        def poll(self):
            return 0

    monkeypatch.setattr(decoder.subprocess, "Popen", Process)
    settings = decoder.RawSettings(backend="rawtherapee", rawtherapee_path="rawtherapee-cli.exe", pp3_path=str(profile))
    pixels = decoder.decode_raw(source, settings)
    assert pixels.dtype == np.uint16 and np.all(pixels == 2345)
    command, options = commands[0]
    assert command[-2:] == ["-c", str(source.resolve())]
    assert "-b16" in command and "-t" in command
    assert all(flag not in command for flag in ("-d", "-s", "-S", "-Y", "-O"))
    assert "shell" not in options and options["stdin"] == decoder.subprocess.DEVNULL
    assert all(not path.exists() for path in directories)
    assert source.read_bytes() == b"mock raw" and profile.read_bytes() == PROFILE


def test_external_cancellation_terminates_process_and_removes_private_temp(tmp_path, monkeypatch):
    source, profile = tmp_path / "camera.arw", tmp_path / "fixed.pp3"
    source.write_bytes(b"raw")
    profile.write_bytes(PROFILE)
    monkeypatch.setattr(decoder.shutil, "which", lambda value: str(tmp_path / "rawtherapee-cli.exe"))
    cancel, processes, directories = Event(), [], []

    class Process:
        returncode = None

        def __init__(self, command, **options):
            processes.append(self)
            directories.append(Path(command[command.index("-o") + 1]).parent)
            cancel.set()

        def poll(self):
            return self.returncode

        def terminate(self):
            self.returncode = -1

        def wait(self, timeout=None):
            return self.returncode

    monkeypatch.setattr(decoder.subprocess, "Popen", Process)
    settings = decoder.RawSettings("rawtherapee", "rawtherapee-cli.exe", str(profile))
    with pytest.raises(Cancelled):
        decoder.decode_raw(source, settings, cancel)
    assert processes[0].returncode == -1
    assert all(not path.exists() for path in directories)
