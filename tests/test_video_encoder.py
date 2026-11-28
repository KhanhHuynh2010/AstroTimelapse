import io
from pathlib import Path
from threading import Event, Thread

import numpy as np
from PIL import Image
import pytest

from astrolapse.core.deflicker_engine import DeflickerSettings
from astrolapse.core.luminance_analyzer import analyze_sequence
from astrolapse.core.sequence_manager import Cancelled
from astrolapse.export import video_encoder as video


def _sources(tmp_path):
    paths = []
    for index, value in enumerate((30, 80, 50)):
        path = tmp_path / f"{index}.png"
        Image.new("RGB", (24, 16), (value, value, value)).save(path)
        paths.append(str(path))
    return paths, analyze_sequence(paths, Event())


@pytest.mark.parametrize("data", [None, [], {"resolution": []}, {"resolution": "8k"},
    {"fps": True}, {"fps": 0}, {"fps": 121}, {"fps": 23.976}, {"codec": "vp9"}, {"hardware": "amd"},
    {"quality": -1}, {"quality": 52}, {"quality": 20.0}, {"fit": "stretch"},
    {"ffmpeg_path": None}, {"ffmpeg_path": "bad\0path"}, {"extra": 1}])
def test_invalid_video_settings(data):
    with pytest.raises(ValueError):
        video.VideoSettings.from_dict(data)


def test_defaults_resolution_and_settings_roundtrip():
    assert video.VideoSettings.from_dict({}) == video.VideoSettings()
    settings = video.VideoSettings("4k", 60, "h265", "cpu", 0, "crop", "custom path/ffmpeg.exe")
    assert video.VideoSettings.from_dict(settings.to_dict()) == settings
    assert settings.dimensions == (3840, 2160)
    assert video.VideoSettings().dimensions == (1920, 1080)


def test_capabilities_missing_and_cancelled(monkeypatch):
    monkeypatch.setattr(video.shutil, "which", lambda name: None)
    with pytest.raises(FileNotFoundError, match="FFmpeg"):
        video.detect_capabilities()
    cancel = Event()
    cancel.set()
    with pytest.raises(Cancelled):
        video.detect_capabilities(cancel=cancel)


def test_encoder_selection_and_safe_command():
    caps = video.VideoCapabilities("ffmpeg.exe", ["libx264", "libx265", "h264_nvenc"])
    assert video._encoder_candidates(video.VideoSettings(), caps) == ["h264_nvenc", "libx264"]
    assert video._encoder_candidates(video.VideoSettings(hardware="cpu"), caps) == ["libx264"]
    with pytest.raises(video.FFmpegError, match="no requested"):
        video._encoder_candidates(video.VideoSettings(codec="h265", hardware="nvenc"), caps)
    command = video._command("a path/ffmpeg.exe", Path("private output.mp4"),
                              video.VideoSettings(), "libx264", 31)
    assert command[0] == "a path/ffmpeg.exe"
    assert command[command.index("-frames:v") + 1] == "31"
    assert command[command.index("-pix_fmt") + 1] == "yuv420p"
    assert "iec61966-2-1" in command
    assert command[-1] == "private output.mp4"
    nvenc = video._command("ffmpeg", "temp.mp4", video.VideoSettings(quality=0), "h264_nvenc", 1)
    assert nvenc[nvenc.index("-qp") + 1] == "0" and "-cq" not in nvenc


def test_aspect_fit_pad_crop_and_source_unchanged(tmp_path):
    source = tmp_path / "wide.png"
    Image.new("RGB", (80, 20), (80, 80, 80)).save(source)
    before = source.read_bytes()
    padded = np.frombuffer(video._prepare_frame(source, 0, (40, 40), "pad"), dtype=np.uint8).reshape(40, 40, 3)
    cropped = np.frombuffer(video._prepare_frame(source, 0, (40, 40), "crop"), dtype=np.uint8).reshape(40, 40, 3)
    assert np.all(padded[:15] == 0) and np.all(padded[15:25] == 80) and np.all(padded[25:] == 0)
    assert np.all(cropped == 80)
    assert source.read_bytes() == before


def _capabilities(monkeypatch, encoders=("h264_nvenc", "libx264")):
    monkeypatch.setattr(video, "detect_capabilities", lambda *args: video.VideoCapabilities("ffmpeg", list(encoders)))


def test_auto_retry_starts_whole_sequence_and_publishes_once(tmp_path, monkeypatch):
    paths, analysis = _sources(tmp_path)
    _capabilities(monkeypatch)
    attempts = []

    def attempt(executable, output, settings, encoder, sources, signatures, corrections, cancel, progress):
        attempts.append((encoder, list(sources)))
        output.write_bytes(b"partial" if encoder.endswith("nvenc") else b"complete video")
        if encoder.endswith("nvenc"):
            raise video.FFmpegError("Synthetic GPU failure")

    monkeypatch.setattr(video, "_run_attempt", attempt)
    output = tmp_path / "video.mp4"
    result = video.render_video(paths, analysis, DeflickerSettings(), output,
                                video.VideoSettings(), Event())
    assert [encoder for encoder, _ in attempts] == ["h264_nvenc", "libx264"]
    assert attempts[0][1] == attempts[1][1] == [Path(path) for path in paths]
    assert result.encoder == "libx264" and result.frame_count == 3
    assert "falling back" in result.warnings[0]
    assert output.read_bytes() == b"complete video"
    assert not list(tmp_path.glob(".astrolapse-video-*"))


@pytest.mark.parametrize("failure", [Cancelled(), ValueError("Source error"), OSError("Source read error")])
def test_cancel_or_source_error_never_retries_and_cleans(tmp_path, monkeypatch, failure):
    paths, analysis = _sources(tmp_path)
    _capabilities(monkeypatch)
    attempts = []

    def fail(*args):
        attempts.append(1)
        args[1].write_bytes(b"partial")
        raise failure

    monkeypatch.setattr(video, "_run_attempt", fail)
    output = tmp_path / "video.mp4"
    with pytest.raises(type(failure)):
        video.render_video(paths, analysis, DeflickerSettings(), output, video.VideoSettings(), Event())
    assert attempts == [1] and not output.exists()
    assert not list(tmp_path.glob(".astrolapse-video-*"))


def test_render_rejects_invalid_stale_failed_and_existing(tmp_path, monkeypatch):
    paths, analysis = _sources(tmp_path)
    settings = video.VideoSettings()
    output = tmp_path / "video.mp4"
    output.write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        video.render_video(paths, analysis, DeflickerSettings(), output, settings, Event())
    assert output.read_bytes() == b"existing"
    with pytest.raises(ValueError, match="extension"):
        video.render_video(paths, analysis, DeflickerSettings(), tmp_path / "bad.avi", settings, Event())
    with pytest.raises(ValueError, match="Analyze"):
        video.render_video(paths, None, DeflickerSettings(), tmp_path / "new.mp4", settings, Event())
    Path(paths[1]).write_bytes(b"broken")
    with pytest.raises(ValueError, match="changed"):
        video.render_video(paths, analysis, DeflickerSettings(), tmp_path / "new.mp4", settings, Event())
    failed = analyze_sequence(paths, Event())
    with pytest.raises(ValueError, match="failed or missing"):
        video.render_video(paths, failed, DeflickerSettings(), tmp_path / "new.mp4", settings, Event())


def test_late_output_is_preserved(tmp_path, monkeypatch):
    paths, analysis = _sources(tmp_path)
    _capabilities(monkeypatch, ["libx264"])
    output = tmp_path / "late.mp4"

    def attempt(*args):
        args[1].write_bytes(b"complete temp")
        output.write_bytes(b"external")

    monkeypatch.setattr(video, "_run_attempt", attempt)
    with pytest.raises(FileExistsError, match="appeared"):
        video.render_video(paths, analysis, DeflickerSettings(), output, video.VideoSettings(), Event())
    assert output.read_bytes() == b"external"
    assert not list(tmp_path.glob(".astrolapse-video-*"))


def test_cancel_terminates_child_and_unblocks_pipe_writer(tmp_path, monkeypatch):
    entered, released = Event(), Event()

    class Pipe:
        closed = False

        def write(self, value):
            entered.set()
            assert released.wait(3)
            raise OSError("Child pipe closed")

        def close(self):
            self.closed = True

    class Process:
        def __init__(self, *args, **kwargs):
            self.stdin = Pipe()
            self.stdout = io.BytesIO()
            self.stderr = io.BytesIO()
            self.returncode = None

        def poll(self):
            return self.returncode

        def terminate(self):
            self.returncode = -1
            released.set()

        def kill(self):
            self.terminate()

        def wait(self, timeout=None):
            return self.returncode

    monkeypatch.setattr(video.subprocess, "Popen", Process)
    monkeypatch.setattr(video, "_prepare_frame", lambda *args: b"one frame")
    paths, analysis = _sources(tmp_path)
    cancel, errors = Event(), []

    def run():
        try:
            video._run_attempt("ffmpeg", tmp_path / "temp.mp4", video.VideoSettings(), "libx264",
                [Path(p) for p in paths], analysis.signatures, [0, 0, 0], cancel, lambda *args: None)
        except Exception as error:
            errors.append(error)

    thread = Thread(target=run)
    thread.start()
    assert entered.wait(2)
    cancel.set()
    thread.join(timeout=3)
    assert not thread.is_alive() and released.is_set()
    assert len(errors) == 1 and isinstance(errors[0], Cancelled)


def test_amd_amf_selection_command_and_auto_order():
    caps = video.VideoCapabilities("ffmpeg.exe", ["libx264", "libx265", "h264_nvenc", "hevc_nvenc",
                                                  "h264_amf", "hevc_amf"])
    assert video._encoder_candidates(video.VideoSettings(), caps) == ["h264_nvenc", "h264_amf", "libx264"]
    assert video._encoder_candidates(video.VideoSettings(hardware="amf", codec="h265"), caps) == ["hevc_amf"]
    command = video._command("ffmpeg", "o.mp4", video.VideoSettings(quality=18), "h264_amf", 10)
    assert command[command.index("-rc") + 1] == "cqp"
    assert all(command[command.index(flag) + 1] == "18" for flag in ("-qp_i", "-qp_p", "-qp_b"))
    hevc = video._command("ffmpeg", "o.mp4", video.VideoSettings(codec="h265", quality=22), "hevc_amf", 10)
    assert "-qp_b" not in hevc and hevc[hevc.index("-qp_p") + 1] == "22" and "hvc1" in hevc
    assert "-crf" not in command and video.is_hardware_encoder("hevc_amf")


def test_auto_falls_through_failed_nvenc_and_amf_to_cpu(tmp_path, monkeypatch):
    _capabilities(monkeypatch, ("h264_nvenc", "h264_amf", "libx264"))
    attempts = []

    def run(executable, output, settings, encoder, *args, **kwargs):
        attempts.append(encoder)
        output.write_bytes(b"video")
        if encoder != "libx264":
            raise video.FFmpegError(f"{encoder}: no device")

    monkeypatch.setattr(video, "_run_attempt", run)
    paths, analysis = _sources(tmp_path)
    result = video.render_video(paths, analysis, DeflickerSettings(), tmp_path / "out.mp4",
                                video.VideoSettings(), Event())
    assert attempts == ["h264_nvenc", "h264_amf", "libx264"] and result.encoder == "libx264"
    assert "falling back to h264_amf" in result.warnings[0] and "falling back to libx264" in result.warnings[1]


def test_packaged_build_prefers_bundled_ffmpeg_and_explicit_path_wins(tmp_path, monkeypatch):
    app = tmp_path / "AstroLapse"
    (app / "ffmpeg").mkdir(parents=True)
    bundled = app / "ffmpeg" / "ffmpeg.exe"
    bundled.write_bytes(b"MZ")
    on_path = tmp_path / "path" / "ffmpeg.exe"
    on_path.parent.mkdir()
    on_path.write_bytes(b"MZ")
    monkeypatch.setattr(video.sys, "executable", str(app / "AstroLapse.exe"))
    monkeypatch.setattr(video.shutil, "which", lambda name: str(on_path) if name == "ffmpeg" else name)

    # Not frozen: never beside the interpreter, only beside the astrolapse package.
    monkeypatch.delattr(video.sys, "frozen", raising=False)
    source_tree = tmp_path / "checkout"
    monkeypatch.setattr(video, "__file__", str(source_tree / "astrolapse" / "export" / "video_encoder.py"))
    assert video.bundled_ffmpeg() is None
    assert video._resolve_ffmpeg("") == str(on_path.resolve())
    (source_tree / "ffmpeg").mkdir(parents=True)
    portable = source_tree / "ffmpeg" / "ffmpeg.exe"
    portable.write_bytes(b"MZ")
    assert video._resolve_ffmpeg("") == str(portable.resolve())

    monkeypatch.setattr(video.sys, "frozen", True, raising=False)
    assert video._resolve_ffmpeg("") == str(bundled.resolve())
    assert video._resolve_ffmpeg(str(on_path)) == str(on_path.resolve())

    # Without the bundled copy a packaged build falls back to PATH.
    bundled.unlink()
    assert video._resolve_ffmpeg("") == str(on_path.resolve())
