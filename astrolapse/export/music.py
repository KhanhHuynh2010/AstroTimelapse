"""Music waveform overview for the soundtrack editor (no Qt).

FFmpeg decodes the first audio stream to mono 16-bit PCM at a low sample rate;
the absolute peak of each time bin gives the waveform drawn in the GUI. The
music file is only read.
"""
from dataclasses import dataclass
from pathlib import Path
import subprocess
import time

import numpy as np

from astrolapse.core.sequence_manager import Cancelled
from .video_encoder import _resolve_ffmpeg, _stop_process, _subprocess_options

WAVEFORM_RATE = 8000
MAX_SECONDS = 2 * 3600
_DECODE_TIMEOUT = 120.0


@dataclass(frozen=True)
class Waveform:
    duration: float
    peaks: np.ndarray  # values in [0, 1], one per bin

    def peak_at(self, seconds):
        if not len(self.peaks) or self.duration <= 0:
            return 0.0
        index = int(seconds / self.duration * len(self.peaks))
        return float(self.peaks[min(max(index, 0), len(self.peaks) - 1)])


def fade_gain(seconds, duration, fade_in, fade_out):
    """Linear gain at a video time, matching FFmpeg afade's default triangular curve."""
    gain = 1.0
    if fade_in > 0 and seconds < fade_in:
        gain = min(gain, seconds / fade_in)
    if fade_out > 0 and seconds > duration - fade_out:
        gain = min(gain, (duration - seconds) / fade_out)
    return min(1.0, max(0.0, gain))


def peaks_from_samples(samples, bins):
    """Absolute peak per bin of int16 samples, normalized to [0, 1]."""
    samples = np.asarray(samples, dtype=np.int16)
    if not samples.size or bins < 1:
        return np.zeros(0)
    bins = min(bins, samples.size)
    edges = np.linspace(0, samples.size, bins + 1).astype(int)
    magnitude = np.abs(samples.astype(np.int32))
    return np.maximum.reduceat(magnitude, edges[:-1]) / 32768.0


def load_waveform(ffmpeg_path, audio_path, bins=2000, cancel=None):
    """Decode a waveform overview; ValueError when no audio stream can be read."""
    executable = _resolve_ffmpeg(ffmpeg_path)
    process = subprocess.Popen([executable, "-hide_banner", "-nostdin", "-v", "error",
        "-i", str(audio_path), "-map", "0:a:0", "-t", str(MAX_SECONDS), "-ac", "1",
        "-ar", str(WAVEFORM_RATE), "-f", "s16le", "pipe:1"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        **_subprocess_options())
    deadline = time.monotonic() + _DECODE_TIMEOUT
    try:
        while True:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            if time.monotonic() > deadline:
                raise ValueError("Reading the music waveform timed out")
            try:
                output, error = process.communicate(timeout=0.1)
                break
            except subprocess.TimeoutExpired:
                continue
        if process.returncode or not output:
            detail = error.decode("utf-8", "replace").strip()[-500:]
            raise ValueError(f"Cannot read an audio stream from {Path(audio_path).name}: {detail}")
    finally:
        _stop_process(process)
        for pipe in (process.stdout, process.stderr):
            if pipe:
                pipe.close()
    samples = np.frombuffer(output[:len(output) // 2 * 2], dtype="<i2")
    return Waveform(samples.size / WAVEFORM_RATE, peaks_from_samples(samples, bins))
