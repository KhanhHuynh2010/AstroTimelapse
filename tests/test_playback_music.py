"""Playback preview, exposure LUT and music in rendered video."""
import json
import math
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import shutil
import struct
import subprocess
from threading import Event
import time
import wave

import numpy as np
from PIL import Image
import pytest

from astrolapse.core.deflicker_engine import DeflickerSettings, apply_exposure, exposure_lut_8bit
from astrolapse.core.luminance_analyzer import analyze_sequence
from astrolapse.export import video_encoder as video


def write_tone(path, seconds, rate=22050):
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(rate)
        stream.writeframes(b"".join(struct.pack("<h", int(4000 * math.sin(i / 8)))
                                    for i in range(int(rate * seconds))))
    return path


@pytest.mark.parametrize("ev", [-1.7, -0.25, 0.3, 2.0])
def test_exposure_lut_matches_full_correction(ev):
    pixels = np.random.default_rng(1).integers(0, 256, (37, 23, 3), dtype=np.uint8)
    np.testing.assert_array_equal(exposure_lut_8bit(ev)[pixels], apply_exposure(pixels, ev))


def test_music_settings_validation_and_legacy_projects():
    assert video.VideoSettings.from_dict({"fps": 30}).audio_path == ""
    assert video.VideoSettings(audio_path="C:/music/song.MP3").audio_path.endswith("MP3")
    for bad in ("song.txt", "clip.mp4", 3):
        with pytest.raises(ValueError):
            video.VideoSettings(audio_path=bad)


def test_command_maps_trims_pads_and_fades_music():
    silent = video._command("ffmpeg", "out.mp4", video.VideoSettings(), "libx264", 48)
    assert "-an" in silent and "-c:a" not in silent
    settings = video.VideoSettings(fps=24, audio_path="music track.wav")
    command = video._command("ffmpeg", "out.mp4", settings, "libx264", 48)
    assert "-an" not in command
    assert command[command.index("-i", command.index("pipe:0")) + 1] == "music track.wav"
    assert command[command.index("-map") + 1] == "0:v:0" and "1:a:0" in command
    assert command[command.index("-c:a") + 1] == "aac"
    assert command[command.index("-t") + 1] == "2.000000"
    assert command[command.index("-af") + 1] == "apad,afade=t=out:st=0.000000:d=2.000000"
    long = video._command("ffmpeg", "o.mp4", video.VideoSettings(fps=25, audio_path="a.mp3"), "libx264", 250)
    assert long[long.index("-af") + 1] == "apad,afade=t=out:st=8.000000:d=2.000000"
    assert command[-1] == "out.mp4"


@pytest.fixture(scope="module")
def tools():
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg and ffprobe are required")
    if "libx264" not in video.detect_capabilities(ffmpeg).encoders:
        pytest.skip("libx264 is not advertised")
    return ffmpeg, ffprobe


def _frames(tmp_path, count=48):
    folder = tmp_path / "photos"
    folder.mkdir()
    paths = []
    for index in range(count):
        path = folder / f"f{index:03}.png"
        Image.new("RGB", (32, 18), (60 + index % 3 * 20,) * 3).save(path)
        paths.append(str(path))
    return paths, analyze_sequence(paths, Event())


def _streams(ffprobe, path):
    result = subprocess.run([ffprobe, "-v", "error", "-show_entries", "stream=codec_type,codec_name,duration",
                             "-of", "json", str(path)], check=True, capture_output=True, timeout=60)
    return {stream["codec_type"]: stream for stream in json.loads(result.stdout)["streams"]}


@pytest.mark.parametrize("music_seconds", [0.7, 5.0])
def test_real_render_with_short_or_long_music_matches_video_length(tmp_path, tools, music_seconds):
    paths, analysis = _frames(tmp_path)
    music = write_tone(tmp_path / "music.wav", music_seconds)
    before = music.read_bytes()
    settings = video.VideoSettings(hardware="cpu", fps=24, audio_path=str(music))
    result = video.render_video(paths, analysis, DeflickerSettings(), tmp_path / "out.mp4", settings, Event())
    streams = _streams(tools[1], result.path)
    assert streams["video"]["codec_name"] == "h264" and streams["audio"]["codec_name"] == "aac"
    # 48 frames at 24 FPS: audio is padded or trimmed to two seconds (AAC framing tolerance).
    assert float(streams["audio"]["duration"]) == pytest.approx(2.0, abs=0.05)
    assert float(streams["video"]["duration"]) == pytest.approx(2.0, abs=0.05)
    assert result.frame_count == 48 and music.read_bytes() == before


def test_unreadable_music_fails_before_encoding_without_retry(tmp_path, tools, monkeypatch):
    paths, analysis = _frames(tmp_path, 4)
    music = tmp_path / "broken.mp3"
    music.write_bytes(b"this is not audio")
    attempts = []
    monkeypatch.setattr(video, "_run_attempt", lambda *args, **kwargs: attempts.append(args))
    with pytest.raises(ValueError, match="Cannot read an audio stream"):
        video.render_video(paths, analysis, DeflickerSettings(), tmp_path / "out.mp4",
                           video.VideoSettings(audio_path=str(music)), Event())
    assert not attempts and not list(tmp_path.glob("*.mp4"))
    with pytest.raises(ValueError, match="does not exist"):
        video.render_video(paths, analysis, DeflickerSettings(), tmp_path / "out.mp4",
                           video.VideoSettings(audio_path=str(tmp_path / "missing.wav")), Event())


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _window(app, tmp_path, count=30):
    from astrolapse.gui.main_window import MainWindow
    folder = tmp_path / "seq"
    folder.mkdir()
    for index in range(count):
        Image.new("RGB", (40, 30), (40 + (index % 2) * 60,) * 3).save(folder / f"img{index:03}.jpg")
    window = MainWindow(tmp_path / "cache")
    window.resize(900, 700)
    window.start_import(folder)
    wait(app, lambda: window.import_worker is None and window.sequence is not None)
    wait(app, lambda: window.preview_worker is None)
    return window


def wait(app, condition, seconds=20):
    end = time.monotonic() + seconds
    while not condition():
        app.processEvents()
        assert time.monotonic() < end, "Timed out"
        time.sleep(0.005)
    app.processEvents()


def test_playback_runs_in_order_to_the_end_and_stops_on_navigation(app, tmp_path):
    window = _window(app, tmp_path)
    shown = []
    window.playback.frame_ready.connect(lambda index, image: shown.append((index, image)))
    window.sequence.video_settings = video.VideoSettings(fps=60)
    window.toggle_playback()
    assert window.playback.playing and window.play_button.text() == "Pause"
    wait(app, lambda: not window.playback.playing)
    indices = [index for index, _ in shown]
    assert indices == sorted(indices) and indices[-1] == 29 and window.current == 29
    assert all(image is not None and not image.isNull() for _, image in shown)
    assert window.play_button.text() == "Play"
    # From the last frame Play restarts at the beginning; navigating stops it.
    window.toggle_playback()
    wait(app, lambda: len(shown) > len(indices))
    window.navigate(5)
    assert not window.playback.playing and window.current == 5
    window.dirty = False
    window.close()


def test_corrected_playback_applies_exposure_lut(app, tmp_path, monkeypatch):
    window = _window(app, tmp_path, 8)
    window.start_analysis()
    wait(app, lambda: window.analysis_worker is None)
    window.deflicker.mode.setCurrentIndex(1)
    wait(app, lambda: window.preview_worker is None)
    shown = {}
    window.playback.frame_ready.connect(lambda index, image: shown.setdefault(index, image))
    window.sequence.video_settings = video.VideoSettings(fps=24)
    window.navigate(0)
    window.toggle_playback()
    wait(app, lambda: not window.playback.playing)
    assert "corrected" in window.preview_source.text() or window.current == 7
    # Alternating frames are pulled toward a common level, so they look closer than the originals.
    def level(image):
        return image.pixelColor(image.width() // 2, image.height() // 2).red()
    # Timing may drop a frame under load, so compare every frame actually shown.
    levels = [level(image) for image in shown.values()]
    assert len(levels) >= 4 and {index % 2 for index in shown} == {0, 1}
    assert max(levels) - min(levels) < 60 - 10  # Originals alternate between 40 and 100.
    window.dirty = False
    window.close()


def test_import_music_sets_video_settings_and_label(app, tmp_path):
    window = _window(app, tmp_path, 48)
    window.sequence.video_settings = video.VideoSettings(fps=24)
    music = write_tone(tmp_path / "song.wav", 0.2)
    window.set_music(str(music))
    assert window.sequence.video_settings.audio_path == str(music.resolve())
    assert window.dirty and "song.wav" in window.music_label.text()
    assert window.frame_label.text().endswith("/ 0:02.0")
    errors = []
    window.show_error = errors.append
    window.set_music(str(tmp_path / "notes.txt"))  # Rejected: not an audio type.
    assert window.sequence.video_settings.audio_path == str(music.resolve()) and errors
    window.set_music("")
    assert "no music" in window.music_label.text()
    window.dirty = False
    window.close()


def test_speed_control_sets_fps_duration_and_retimes_playback(app, tmp_path):
    window = _window(app, tmp_path, 48)
    assert window.speed.value() == window.sequence.video_settings.fps == 24
    window.dirty = False
    window.speed.setValue(12)
    assert window.sequence.video_settings.fps == 12 and window.dirty
    assert window.frame_label.text() == "1 / 48   0:00.0 / 0:04.0"
    window.navigate(24)
    assert window.frame_label.text() == "25 / 48   0:02.0 / 0:04.0"
    window.navigate(0)
    shown = []
    window.playback.frame_ready.connect(lambda index, image: shown.append((index, time.monotonic())))
    window.toggle_playback()
    wait(app, lambda: len(shown) >= 3)
    window.speed.setValue(120)  # Faster while playing: continues from the frame on screen.
    assert window.playback.playing and window.playback.fps == 120
    started = time.monotonic()
    wait(app, lambda: not window.playback.playing)
    assert time.monotonic() - started < 2.0  # About 45 frames at 120 FPS, not 3.8 s at 12.
    indices = [index for index, _ in shown]
    assert indices == sorted(indices) and indices[-1] == 47
    reopened = video.VideoSettings.from_dict(window.sequence.video_settings.to_dict())
    assert reopened.fps == 120
    window.dirty = False
    window.close()


@pytest.mark.parametrize("action", ["render", "export"])
def test_render_or_export_before_analysis_analyzes_then_opens_dialog(app, tmp_path, monkeypatch, action):
    import astrolapse.gui.main_window as main_window
    window = _window(app, tmp_path, 6)
    assert window.sequence.analysis is None
    assert window.render_action.isEnabled() and window.export_action.isEnabled()
    opened = []

    class FakeDialog:
        def __init__(self, *args, **kwargs):
            opened.append(window.sequence.analysis is not None)

        def exec(self):
            return False

    monkeypatch.setattr(main_window, "VideoRenderDialog", FakeDialog)
    monkeypatch.setattr(main_window, "ImageExportDialog", FakeDialog)
    (window.render_images if action == "render" else window.export_images)()
    assert window.analysis_worker is not None and not opened
    wait(app, lambda: opened)
    assert opened == [True] and window.after_analysis is None
    window.dirty = False
    window.close()


@pytest.mark.parametrize("dtype", [np.uint8, np.uint16, np.dtype(">u2")])
@pytest.mark.parametrize("ev", [-3.0, -0.2, 0.01, 1.5, 10.0])
def test_lookup_table_exposure_is_bit_identical_to_reference(dtype, ev):
    from astrolapse.core.deflicker_engine import _exposure_reference
    maximum = np.iinfo(np.dtype(dtype)).max
    pixels = np.random.default_rng(7).integers(0, maximum + 1, (41, 29, 3)).astype(dtype)
    result = apply_exposure(pixels, ev)
    assert result.dtype == pixels.dtype and result.shape == pixels.shape
    np.testing.assert_array_equal(result, _exposure_reference(pixels, ev))
