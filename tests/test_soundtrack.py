"""Soundtrack editing: music start (trim intro), fade in/out, waveform and GUI."""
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

from astrolapse.core.deflicker_engine import DeflickerSettings
from astrolapse.core.luminance_analyzer import analyze_sequence
from astrolapse.export import music
from astrolapse.export import video_encoder as video

FFMPEG = shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="FFmpeg is required")
RATE = 22050


def write_song(path, sections):
    """sections: list of (seconds, amplitude); a 440 Hz tone at each amplitude."""
    frames = []
    for seconds, amplitude in sections:
        for i in range(int(RATE * seconds)):
            frames.append(struct.pack("<h", int(amplitude * 30000 * math.sin(2 * math.pi * 440 * i / RATE))))
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(RATE)
        stream.writeframes(b"".join(frames))
    return path


def test_music_settings_validation_and_backward_compatibility():
    legacy = video.VideoSettings.from_dict({"audio_path": "C:/song.mp3"})
    assert (legacy.audio_start, legacy.audio_fade_in, legacy.audio_fade_out) == (0.0, 0.0, 2.0)
    assert video.VideoSettings(audio_start=12.5, audio_fade_in=1, audio_fade_out=0).audio_fade_out == 0
    for bad in ({"audio_start": -1}, {"audio_start": float("nan")}, {"audio_fade_in": 31},
                {"audio_fade_out": True}, {"audio_start": "3"}):
        with pytest.raises(ValueError):
            video.VideoSettings(**bad)


def test_command_seeks_music_and_builds_fade_filters():
    settings = video.VideoSettings(fps=24, audio_path="song.mp3", audio_start=12.5,
                                   audio_fade_in=1.5, audio_fade_out=3)
    command = video._command("ffmpeg", "out.mp4", settings, "libx264", 240)
    seek = command.index("-ss")
    assert command[seek + 1] == "12.500000" and command[seek + 2:seek + 4] == ["-i", "song.mp3"]
    assert command[command.index("-af") + 1] == (
        "apad,afade=t=in:st=0:d=1.500000,afade=t=out:st=7.000000:d=3.000000")
    plain = video._command("ffmpeg", "o.mp4", video.VideoSettings(audio_path="a.mp3", audio_fade_out=0),
                           "libx264", 24)
    assert "-ss" not in plain and plain[plain.index("-af") + 1] == "apad"
    # Fades longer than the video are limited to its length.
    short = video._command("ffmpeg", "o.mp4", video.VideoSettings(fps=24, audio_path="a.mp3",
                           audio_fade_in=30), "libx264", 12)
    assert "afade=t=in:st=0:d=0.500000" in short[short.index("-af") + 1]


def test_fade_gain_and_waveform_peaks():
    assert music.fade_gain(0.5, 10, 1, 2) == pytest.approx(0.5)
    assert music.fade_gain(5, 10, 1, 2) == 1
    assert music.fade_gain(9.5, 10, 1, 2) == pytest.approx(0.25)
    assert music.fade_gain(3, 10, 0, 0) == 1
    peaks = music.peaks_from_samples(np.array([0, 100, -32768, 5, 0, 0], np.int16), 3)
    assert peaks.tolist() == pytest.approx([100 / 32768, 1.0, 0.0])
    assert music.peaks_from_samples(np.array([], np.int16), 10).size == 0


@needs_ffmpeg
def test_load_waveform_duration_and_shape(tmp_path):
    song = write_song(tmp_path / "song.wav", [(1.0, 0.9), (1.0, 0.0), (0.5, 0.3)])
    waveform = music.load_waveform("", song, bins=250)
    assert waveform.duration == pytest.approx(2.5, abs=0.01)
    assert waveform.peak_at(0.5) > 0.7 and waveform.peak_at(1.5) < 0.01
    assert 0.2 < waveform.peak_at(2.25) < 0.4
    broken = tmp_path / "broken.mp3"
    broken.write_bytes(b"not audio")
    with pytest.raises(ValueError, match="Cannot read an audio stream"):
        music.load_waveform("", broken)


def _render_audio(tmp_path, settings, name):
    folder = tmp_path / f"frames-{name}"
    folder.mkdir()
    paths = []
    for index in range(48):
        path = folder / f"f{index:02}.png"
        Image.new("RGB", (32, 18), (90, 90, 90)).save(path)
        paths.append(path)
    analysis = analyze_sequence(paths, Event())
    result = video.render_video(paths, analysis, DeflickerSettings(), tmp_path / f"{name}.mp4", settings, Event())
    pcm = subprocess.run([FFMPEG, "-v", "error", "-i", result.path, "-map", "0:a:0", "-ac", "1", "-ar", str(RATE),
                          "-f", "s16le", "-"], capture_output=True, check=True, timeout=60).stdout
    return np.frombuffer(pcm, "<i2").astype(float) / 32768


def rms(samples, start, end):
    part = samples[int(start * RATE):int(end * RATE)]
    return float(np.sqrt(np.mean(part ** 2)))


@needs_ffmpeg
def test_real_render_starts_music_at_chosen_point_with_fades(tmp_path):
    # One silent second, then a loud tone: starting at 1 s skips the silent intro.
    song = write_song(tmp_path / "song.wav", [(1.0, 0.0), (3.0, 0.8)])
    base = dict(hardware="cpu", fps=24, audio_path=str(song), audio_fade_out=0)
    untrimmed = _render_audio(tmp_path, video.VideoSettings(**base), "untrimmed")
    trimmed = _render_audio(tmp_path, video.VideoSettings(**base, audio_start=1.0), "trimmed")
    assert rms(untrimmed, 0.1, 0.8) < 0.01 < 0.3 < rms(trimmed, 0.1, 0.8)
    faded = _render_audio(tmp_path, video.VideoSettings(**{**base, "audio_fade_out": 1.0},
                          audio_start=1.0, audio_fade_in=1.0), "faded")
    assert len(faded) / RATE == pytest.approx(2.0, abs=0.05)
    middle = rms(faded, 0.95, 1.05)
    assert rms(faded, 0.0, 0.1) < 0.2 * middle and rms(faded, 1.9, 2.0) < 0.2 * middle


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def wait(app, condition, seconds=20):
    end = time.monotonic() + seconds
    while not condition():
        app.processEvents()
        assert time.monotonic() < end, "Timed out"
        time.sleep(0.005)
    app.processEvents()


@needs_ffmpeg
def test_music_tab_drag_fades_and_playback_offset(app, tmp_path, monkeypatch):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from astrolapse.gui import playback
    from astrolapse.gui.main_window import MainWindow

    played = []

    class SilentMusic:
        source = ""

        def __init__(self, on_error=None):
            pass

        def play(self, path, seconds):
            self.source = path
            played.append(seconds)

        def set_volume(self, gain):
            pass

        def stop(self):
            pass

    monkeypatch.setattr(playback, "MusicPlayer", SilentMusic)
    folder = tmp_path / "seq"
    folder.mkdir()
    for index in range(48):
        Image.new("RGB", (40, 30), (80, 80, 80)).save(folder / f"img{index:02}.jpg")
    window = MainWindow(tmp_path / "cache")
    window.resize(1000, 800)
    window.show()
    window.start_import(folder)
    wait(app, lambda: window.import_worker is None and window.sequence is not None)
    window.sequence.video_settings = video.VideoSettings(fps=24)  # 2 s of video
    song = write_song(tmp_path / "song.wav", [(10.0, 0.5)])
    window.set_music(str(song))
    window.tabs.setCurrentIndex(2)
    track = window.soundtrack
    wait(app, lambda: track.waveform is not None)
    assert track.duration == pytest.approx(10, abs=0.05) and track.video_duration == pytest.approx(2)
    # Drag the region from its middle by half the track width: about +5 s.
    rect = track._track()
    start_x = int(track._x(1.0))
    QTest.mousePress(track, Qt.MouseButton.LeftButton, pos=QPoint(start_x, int(rect.center().y())))
    QTest.mouseMove(track, QPoint(start_x + int(rect.width() / 2), int(rect.center().y())))
    QTest.mouseRelease(track, Qt.MouseButton.LeftButton, pos=QPoint(start_x + int(rect.width() / 2),
                                                                       int(rect.center().y())))
    assert window.sequence.video_settings.audio_start == pytest.approx(5.0, abs=0.2)
    # Clicking far right clamps so the region still fits inside the song (10 - 2 s).
    QTest.mouseClick(track, Qt.MouseButton.LeftButton, pos=QPoint(int(rect.right()) - 1, int(rect.center().y())))
    assert window.sequence.video_settings.audio_start == pytest.approx(8.0)
    window.music_fade_in.setValue(1.5)
    window.music_fade_out.setValue(0)
    settings = window.sequence.video_settings
    assert (settings.audio_fade_in, settings.audio_fade_out) == (1.5, 0) and window.dirty
    window.navigate(12)
    assert track.playhead == pytest.approx(8.5)
    window.toggle_playback()
    assert played and played[0] == pytest.approx(8.5)  # Music starts at the chosen point + frame time.
    window.stop_playback()
    # Changing the song resets its start; the render dialog keeps start/fades.
    from astrolapse.gui.video_dialog import VideoRenderDialog
    dialog = VideoRenderDialog(str(folder), window.sequence.video_settings, window)
    kept = dialog.settings()
    assert (kept.audio_start, kept.audio_fade_in, kept.audio_fade_out) == (8.0, 1.5, 0)
    dialog.audio_path.setText(str(tmp_path / "other.wav"))
    assert dialog.settings().audio_start == 0
    dialog.close()
    window.set_music(str(write_song(tmp_path / "other.wav", [(3.0, 0.5)])))
    assert window.sequence.video_settings.audio_start == 0
    window.dirty = False
    window.close()


def test_app_icon_is_optional_and_loaded_when_present(app, tmp_path, monkeypatch):
    from astrolapse.gui import app_icon
    monkeypatch.setattr(app_icon, "resources_dir", lambda: tmp_path)
    assert app_icon.icon_path() is None and not app_icon.apply_app_icon(app)
    Image.new("RGBA", (256, 256), (30, 120, 200, 255)).save(tmp_path / "app.png")
    assert app_icon.icon_path() == tmp_path / "app.png" and app_icon.apply_app_icon(app)
    assert not app.windowIcon().isNull()
    (tmp_path / "app.ico").write_bytes(b"broken")  # .ico is preferred but unreadable here.
    assert app_icon.icon_path() == tmp_path / "app.ico" and not app_icon.apply_app_icon(app)


def test_real_music_preview_honors_start_on_first_play_and_reports_errors(app, tmp_path):
    from astrolapse.gui.playback import MusicPlayer
    errors = []
    player = MusicPlayer(on_error=errors.append)
    if not player.available:
        pytest.skip("QtMultimedia is unavailable")
    player.set_volume(0.0)
    player.play(str(write_song(tmp_path / "ten.wav", [(10.0, 0.3)])), 6.0)
    wait(app, lambda: player.player.position() >= 6000, seconds=10)
    assert not errors
    player.stop()
    broken = tmp_path / "broken.mp3"
    broken.write_bytes(b"not audio at all")
    player.play(str(broken), 0)
    wait(app, lambda: errors, seconds=10)
    assert errors[0].startswith("Music preview failed")
    player.stop()
