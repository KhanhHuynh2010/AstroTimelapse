"""Real FFmpeg encode/decode checks; skipped only when tools/codecs are absent."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from threading import Event

import numpy as np
from PIL import Image
import pytest

from astrolapse.core.deflicker_engine import DeflickerSettings
from astrolapse.core.luminance_analyzer import analyze_sequence
from astrolapse.export.video_encoder import VideoSettings, detect_capabilities, render_video


def _run(arguments, timeout=90):
    return subprocess.run(arguments, check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=timeout,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


@pytest.fixture(scope="module")
def video_tools():
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg and ffprobe are required for real video integration checks")
    capabilities = detect_capabilities(ffmpeg)
    if "libx264" not in capabilities.encoders:
        pytest.skip("This FFmpeg build does not advertise libx264")
    return ffmpeg, ffprobe


def _sequence(tmp_path):
    source = tmp_path / "photos"
    source.mkdir()
    levels = [40, 180, 80, 220, 100, 160, 60, 200]
    paths = []
    for index, level in enumerate(levels):
        path = source / f"frame{index:03}.png"
        image = Image.new("RGB", (64, 48), (level, level, level))
        # A 4-row marker survives padding but is outside a centered 16:9 crop
        # from this 4:3 source, distinguishing true cropping from stretching.
        image.paste((230, 10, 10), (0, 0, 64, 4))
        image.save(path)
        paths.append(str(path))
    return paths, levels, analyze_sequence(paths, Event())


@pytest.mark.parametrize("resolution,fit,width,height", [
    ("1080p", "pad", 1920, 1080),
    ("4k", "pad", 3840, 2160),
    ("1080p", "crop", 1920, 1080),
])
def test_real_h264_resolution_fps_order_aspect_and_sources(
        tmp_path, video_tools, resolution, fit, width, height):
    ffmpeg, ffprobe = video_tools
    paths, levels, analysis = _sequence(tmp_path)
    before = [hashlib.sha256(Path(path).read_bytes()).digest() for path in paths]
    destination = tmp_path / "timelapse.mp4"
    progress = []
    settings = VideoSettings(resolution=resolution, fps=24, codec="h264", hardware="cpu",
                             quality=20, fit=fit, ffmpeg_path=ffmpeg)
    result = render_video(paths, analysis, DeflickerSettings(strength=0), destination,
                          settings, Event(), lambda *args: progress.append(args))
    assert Path(result.path).resolve() == destination.resolve()
    assert result.encoder == "libx264"
    assert result.frame_count == len(levels)
    assert destination.is_file() and destination.stat().st_size > 0
    assert progress

    probe = json.loads(_run([ffprobe, "-v", "error", "-select_streams", "v:0",
        "-count_frames", "-show_entries",
        "stream=codec_name,width,height,pix_fmt,avg_frame_rate,nb_read_frames,color_space,color_transfer,color_primaries",
        "-of", "json", str(destination)]).stdout)
    stream = probe["streams"][0]
    assert (stream["width"], stream["height"]) == (width, height)
    assert stream["codec_name"] == "h264"
    assert stream["pix_fmt"] == "yuv420p"
    assert stream["avg_frame_rate"] == "24/1"
    assert int(stream["nb_read_frames"]) == len(levels)
    assert stream["color_space"] == "bt709"
    assert stream["color_primaries"] == "bt709"
    assert stream["color_transfer"] == "iec61966-2-1"

    # Decode every full output frame; shrink after decoding to keep test RAM small.
    decoded = _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(destination),
                    "-vf", "scale=64:36", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]).stdout
    frames = np.frombuffer(decoded, dtype=np.uint8).reshape(-1, 36, 64, 3)
    assert len(frames) == len(levels)
    center = frames[:, 8:28, 20:44].mean(axis=(1, 2, 3))
    np.testing.assert_allclose(center, levels, atol=5, rtol=0)
    sides = frames[:, :, :4].mean(axis=(1, 2, 3))
    if fit == "pad":
        assert np.all(sides < 5)
        top_marker = frames[:, 0:2, 20:44].mean(axis=(1, 2))
        assert np.all(top_marker[:, 0] > 200)
        assert np.all(top_marker[:, 1:] < 30)
    else:
        np.testing.assert_allclose(sides, levels, atol=5, rtol=0)
        cropped_top = frames[:, 2:4, 20:44].mean(axis=(1, 2, 3))
        np.testing.assert_allclose(cropped_top, levels, atol=5, rtol=0)
    assert before == [hashlib.sha256(Path(path).read_bytes()).digest() for path in paths]
    assert sorted(path.name for path in tmp_path.iterdir()) == ["photos", "timelapse.mp4"]


def test_real_auto_selection_uses_runtime_encoder_or_falls_back(tmp_path, video_tools):
    ffmpeg, ffprobe = video_tools
    paths, _, _ = _sequence(tmp_path)
    paths = paths[:3]
    analysis = analyze_sequence(paths, Event())
    capabilities = detect_capabilities(ffmpeg)
    destination = tmp_path / "automatic.mp4"
    result = render_video(paths, analysis, DeflickerSettings(strength=0), destination,
        VideoSettings(hardware="auto", ffmpeg_path=ffmpeg), Event())
    assert result.encoder in {"libx264", "h264_nvenc", "h264_amf"}
    order = [name for name in ("h264_nvenc", "h264_amf", "libx264") if name in capabilities.encoders]
    # Advertising an encoder does not guarantee that GPU is present: every
    # encoder tried before the one that succeeded must be reported.
    assert len(result.warnings) == order.index(result.encoder)
    probe = json.loads(_run([ffprobe, "-v", "error", "-select_streams", "v:0",
        "-count_frames", "-show_entries", "stream=nb_read_frames,codec_name",
        "-of", "json", str(destination)]).stdout)
    assert probe["streams"][0]["codec_name"] == "h264"
    assert int(probe["streams"][0]["nb_read_frames"]) == 3
    _run([ffmpeg, "-v", "error", "-i", str(destination), "-f", "null", "-"])
    assert sorted(path.name for path in tmp_path.iterdir()) == ["automatic.mp4", "photos"]


def test_real_hevc_cpu_30fps_when_available(tmp_path, video_tools):
    ffmpeg, ffprobe = video_tools
    if "libx265" not in detect_capabilities(ffmpeg).encoders:
        pytest.skip("This FFmpeg build does not advertise libx265")
    paths, levels, _ = _sequence(tmp_path)
    paths, levels = paths[:3], levels[:3]
    analysis = analyze_sequence(paths, Event())
    destination = tmp_path / "hevc.mp4"
    result = render_video(paths, analysis, DeflickerSettings(strength=0), destination,
        VideoSettings(codec="h265", hardware="cpu", fps=30, ffmpeg_path=ffmpeg), Event())
    assert result.encoder == "libx265" and result.frame_count == 3
    probe = json.loads(_run([ffprobe, "-v", "error", "-select_streams", "v:0",
        "-count_frames", "-show_entries", "stream=nb_read_frames,codec_name,avg_frame_rate,pix_fmt",
        "-of", "json", str(destination)]).stdout)
    stream = probe["streams"][0]
    assert stream["codec_name"] == "hevc"
    assert stream["avg_frame_rate"] == "30/1"
    assert stream["pix_fmt"] == "yuv420p"
    assert int(stream["nb_read_frames"]) == 3
    decoded = _run([ffmpeg, "-v", "error", "-i", str(destination), "-vf", "scale=64:36",
        "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]).stdout
    frames = np.frombuffer(decoded, dtype=np.uint8).reshape(-1, 36, 64, 3)
    assert len(frames) == 3
    np.testing.assert_allclose(frames[:, 8:28, 20:44].mean(axis=(1, 2, 3)), levels, atol=5, rtol=0)
    assert sorted(path.name for path in tmp_path.iterdir()) == ["hevc.mp4", "photos"]


@pytest.mark.parametrize("codec", ["h264", "h265"])
def test_real_amd_amf_render_when_this_machine_supports_it(tmp_path, video_tools, codec):
    ffmpeg, ffprobe = video_tools
    encoder = "h264_amf" if codec == "h264" else "hevc_amf"
    if encoder not in detect_capabilities(ffmpeg).encoders:
        pytest.skip(f"FFmpeg does not advertise {encoder}")
    probe = subprocess.run([ffmpeg, "-hide_banner", "-v", "error", "-f", "lavfi", "-i", "color=s=256x256:d=0.1",
                            "-pix_fmt", "yuv420p", "-c:v", encoder, "-f", "null", "-"], capture_output=True,
                           timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if probe.returncode:
        pytest.skip(f"{encoder} is advertised but no usable AMD GPU/driver is present")
    paths, levels, analysis = _sequence(tmp_path)
    result = render_video(paths, analysis, DeflickerSettings(), tmp_path / "amf.mp4",
                          VideoSettings(resolution="4k", codec=codec, hardware="amf"), Event())
    assert result.encoder == encoder and not result.warnings
    streams = json.loads(_run([ffprobe, "-v", "error", "-show_entries", "stream=codec_name,width,height,nb_frames",
                               "-of", "json", result.path]).stdout)["streams"][0]
    assert (streams["width"], streams["height"]) == (3840, 2160)
    assert streams["codec_name"] == codec.replace("h265", "hevc") and int(streams["nb_frames"]) == len(paths)
