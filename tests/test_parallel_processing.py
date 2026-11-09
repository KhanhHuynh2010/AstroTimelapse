"""Parallel frame preparation (video) and parallel/draft luminance analysis."""
import io
from pathlib import Path
import random
import threading
from threading import Event
import time

import numpy as np
from PIL import Image
import pytest

from astrolapse.core import luminance_analyzer as la
from astrolapse.core.luminance_analyzer import analyze_sequence
from astrolapse.core.sequence_manager import Cancelled
from astrolapse.export import video_encoder as video
from astrolapse.core.deflicker_engine import DeflickerSettings


def _live(prefix):
    return [t for t in threading.enumerate() if t.name.startswith(prefix) and t.is_alive()]


class FakeFFmpeg:
    """Collects stdin bytes; 'encodes' every frame once its input is closed."""

    instances = []

    def __init__(self, command, **kwargs):
        FakeFFmpeg.instances.append(self)
        self.output = Path(command[-1])
        self.frames = int(command[command.index("-frames:v") + 1])
        self.data = bytearray()
        self.returncode = None
        process = self

        class Stdin:
            closed = False

            def write(self, view):
                process.data += bytes(view)
                return len(view)

            def close(self):
                if not self.closed:
                    self.closed = True
                    process.output.write_bytes(b"mp4")
                    process.returncode = 0

        self.stdin = Stdin()
        self.stdout = io.BytesIO(f"frame={self.frames}\n".encode())
        self.stderr = io.BytesIO()

    def poll(self):
        return self.returncode

    def terminate(self):
        if self.returncode is None:
            self.returncode = -1

    kill = terminate

    def wait(self, timeout=None):
        return self.returncode


@pytest.fixture
def fake_ffmpeg(monkeypatch):
    FakeFFmpeg.instances = []
    monkeypatch.setattr(video.subprocess, "Popen", FakeFFmpeg)
    return FakeFFmpeg


def _images(tmp_path, count, size=(37, 23)):
    rng = np.random.default_rng(7)
    paths = []
    for index in range(count):
        path = tmp_path / f"{index:03d}.png"
        Image.fromarray(rng.integers(5, 250, (size[1], size[0], 3), dtype=np.uint8)).save(path)
        paths.append(path)
    return paths, analyze_sequence(paths, Event())


def _attempt(tmp_path, paths, analysis, corrections, cancel=None, settings=None):
    video._run_attempt("ffmpeg", tmp_path / "temp.mp4", settings or video.VideoSettings(), "libx264",
        paths, analysis.signatures, corrections, cancel or Event(), lambda *args: None)


def test_parallel_render_sends_identical_bytes_in_frame_order(tmp_path, fake_ffmpeg, monkeypatch):
    paths, analysis = _images(tmp_path, 9)
    corrections = [(-1) ** i * 0.3 * i for i in range(len(paths))]
    settings = video.VideoSettings(resolution="1080p", fit="pad")
    expected = b"".join(video._prepare_frame(p, ev, settings.dimensions, settings.fit)
                        for p, ev in zip(paths, corrections))
    real, delays = video._prepare_frame, random.Random(3)

    def jittered(*args):
        # Out-of-order completion must not reorder output.
        time.sleep(delays.uniform(0, 0.03))
        return real(*args)

    monkeypatch.setattr(video, "_prepare_frame", jittered)
    _attempt(tmp_path, paths, analysis, corrections, settings=settings)
    assert bytes(fake_ffmpeg.instances[0].data) == expected
    assert not _live("AstroLapse video")


def test_parallel_render_bounds_frames_in_flight(tmp_path, fake_ffmpeg, monkeypatch):
    paths, analysis = _images(tmp_path, 20)
    active, peak, lock = [0], [0], threading.Lock()

    def counted(source, *args):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.01)
        with lock:
            active[0] -= 1
        return Path(source).name.encode()

    monkeypatch.setattr(video, "_prepare_frame", counted)
    _attempt(tmp_path, paths, analysis, [0.0] * len(paths))
    workers, _ = video._prepare_limits(paths)
    assert 1 <= peak[0] <= workers
    assert bytes(fake_ffmpeg.instances[0].data) == b"".join(p.name.encode() for p in paths)


def test_cancel_during_parallel_preparation_cleans_up(tmp_path, fake_ffmpeg, monkeypatch):
    paths, analysis = _images(tmp_path, 12)
    started, cancel = Event(), Event()

    def slow(source, *args):
        if Path(source).name == "003.png":
            started.set()
            cancel.wait(5)
        time.sleep(0.02)
        return b"frame"

    monkeypatch.setattr(video, "_prepare_frame", slow)
    threading.Timer(0.0, lambda: started.wait(5) and cancel.set()).start()
    with pytest.raises(Cancelled):
        _attempt(tmp_path, paths, analysis, [0.0] * len(paths), cancel=cancel)
    assert len(fake_ffmpeg.instances[0].data) < len(paths) * len(b"frame")
    assert not _live("AstroLapse video")


def test_decode_error_mid_render_is_source_error_without_cpu_retry(tmp_path, fake_ffmpeg, monkeypatch):
    paths, analysis = _images(tmp_path, 8)
    monkeypatch.setattr(video, "detect_capabilities",
                        lambda *args: video.VideoCapabilities("ffmpeg", ["h264_nvenc", "libx264"]))

    def failing(source, *args):
        if Path(source).name == "004.png":
            raise OSError("Cannot read 004.png")
        return b"ok"

    monkeypatch.setattr(video, "_prepare_frame", failing)
    with pytest.raises(OSError, match="Cannot read 004.png") as caught:
        video.render_video(paths, analysis, DeflickerSettings(), tmp_path / "out.mp4",
                           video.VideoSettings(hardware="auto"), Event())
    assert not isinstance(caught.value, video.FFmpegError)
    assert len(fake_ffmpeg.instances) == 1  # no hardware->CPU retry
    assert bytes(fake_ffmpeg.instances[0].data) == b"ok" * 4  # frames before the failure, in order
    assert not (tmp_path / "out.mp4").exists() and not list(tmp_path.glob(".astrolapse-video-*"))
    assert not _live("AstroLapse video")


def test_source_change_detected_by_parallel_worker(tmp_path, fake_ffmpeg, monkeypatch):
    paths, analysis = _images(tmp_path, 6)
    signatures = list(analysis.signatures)
    signatures[2] = [0, 0]
    monkeypatch.setattr(video, "_prepare_frame", lambda *args: b"x")
    with pytest.raises(ValueError, match="Source changed before render: 002.png"):
        video._run_attempt("ffmpeg", tmp_path / "temp.mp4", video.VideoSettings(), "libx264",
            paths, signatures, [0.0] * len(paths), Event(), lambda *args: None)
    assert bytes(fake_ffmpeg.instances[0].data) == b"xx"
    assert not _live("AstroLapse video")


def test_parallel_analysis_keeps_order_and_progress(tmp_path, monkeypatch):
    paths = []
    for index in range(15):
        path = tmp_path / f"{index:02d}.png"
        value = 20 + 13 * index
        Image.new("RGB", (16, 12), (value, value, value)).save(path)
        paths.append(path)
    sequential = [la.measure_luminance(la.load_luminance(p)).brightness for p in paths]
    real, delays = la.load_luminance, random.Random(5)

    def jittered(path, *args, **kwargs):
        time.sleep(delays.uniform(0, 0.02))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(la, "load_luminance", jittered)
    calls = []
    analysis = analyze_sequence(paths, Event(), lambda *args: calls.append(
        (*args, threading.current_thread() is threading.main_thread())))
    assert [frame.brightness for frame in analysis.frames] == sequential
    assert calls == [(i + 1, len(paths), p.name, True) for i, p in enumerate(paths)]
    assert analysis.signatures == [la.source_signature(p) for p in paths]
    assert not _live("AstroLapse analysis")


def test_parallel_analysis_errors_stay_per_frame(tmp_path):
    paths = []
    for index in range(5):
        path = tmp_path / f"{index}.png"
        Image.new("RGB", (8, 8), (90, 90, 90)).save(path)
        paths.append(path)
    paths[2].write_bytes(b"not an image")
    analysis = analyze_sequence(paths, Event())
    assert [bool(frame.error) for frame in analysis.frames] == [False, False, True, False, False]


def test_parallel_analysis_cancel_cleans_up(tmp_path):
    paths = []
    for index in range(20):
        path = tmp_path / f"{index:02d}.png"
        Image.new("RGB", (8, 8), (index * 10, 50, 50)).save(path)
        paths.append(path)
    cancel, calls = Event(), []

    def progress(done, total, name):
        calls.append(done)
        if done == 3:
            cancel.set()

    with pytest.raises(Cancelled):
        analyze_sequence(paths, cancel, progress)
    assert calls == [1, 2, 3]
    assert not _live("AstroLapse analysis")


def _jpeg(path, size):
    width, height = size
    y, x = np.mgrid[0:height, 0:width]
    rng = np.random.default_rng(11)
    # Smooth scene plus moderate sensor-like noise. Very strong per-pixel noise
    # would bias any averaging decode (sRGB is non-linear); the real 206-frame
    # sequence measured |dEV| <= 0.006.
    base = 40 + 150 * (x / width) * (0.6 + 0.4 * np.sin(y / 37.0)) + rng.normal(0, 4, (height, width))
    rgb = np.clip(np.stack([base, base * 0.9, base * 0.75], -1), 0, 255).astype(np.uint8)
    Image.fromarray(rgb).save(path, quality=92)
    return path


def test_draft_decoding_reduces_scale_but_keeps_oversampling(tmp_path):
    path = _jpeg(tmp_path / "frame.jpg", (2048, 1366))
    with Image.open(path) as image:
        la._draft(image, 256)
        assert image.size == (1024, 683)  # libjpeg 1/2 scale
        assert min(image.size) >= la.DRAFT_OVERSAMPLE * 256
    with Image.open(path) as image:
        la._draft(image, 512)
        assert image.size == (2048, 1366)  # 1/2 would leave fewer than 2 pixels per row sample
    with Image.open(path) as image:
        la._draft(image, 4096)
        assert image.size == (2048, 1366)  # never upscaled or reduced below the grid
    png = tmp_path / "frame.png"
    Image.new("RGB", (2048, 1366), (80, 80, 80)).save(png)
    with Image.open(png) as image:
        la._draft(image, 64)
        assert image.size == (2048, 1366)


def test_draft_decoding_brightness_within_tolerance(tmp_path, monkeypatch):
    path = _jpeg(tmp_path / "frame.jpg", (4096, 2731))
    draft = la.measure_luminance(la.load_luminance(path)).brightness
    monkeypatch.setattr(la, "DRAFT_OVERSAMPLE", 10 ** 9)  # full-resolution decode
    full = la.measure_luminance(la.load_luminance(path)).brightness
    assert abs(np.log2(draft) - np.log2(full)) < 0.01
