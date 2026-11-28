"""Bounded, cancellable FFmpeg video rendering with transactional publication."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass
import logging
import math
import os
from pathlib import Path
from queue import Empty, Full, Queue
import shutil
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time

import numpy as np
from PIL import Image, ImageOps

from astrolapse.core.deflicker_engine import (
    DeflickerSettings, apply_exposure, calculate_corrections, exposure_lut_8_to_16,
    is_pillow_source, load_corrected_rgb, load_source,
)
from astrolapse.core.crop_geometry import CROP_ASPECT_NAMES, MIN_CROP_FRACTION
from astrolapse.core.image_loader import dimensions as image_dimensions
from astrolapse.core.luminance_analyzer import Analysis, source_signature
from astrolapse.core.sequence_manager import Cancelled
from astrolapse.core.raw_decoder import RawSettings, is_raw

log = logging.getLogger(__name__)
# "source" uses the first frame's own size (rounded down to even numbers).
_RESOLUTIONS = {"1080p": (1920, 1080), "1440p": (2560, 1440), "4k": (3840, 2160),
                "1080p-vertical": (1080, 1920), "4k-vertical": (2160, 3840), "source": None}
_MAX_SOURCE_SIDE = 8192
_STALL_SECONDS = 120.0
_PROBE_SECONDS = 15.0
MIN_FPS, MAX_FPS = 1, 120
AUDIO_EXTENSIONS = frozenset({".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus"})
AUDIO_FADE_SECONDS = 2.0
AUDIO_BITRATE = "192k"
MAX_AUDIO_FADE = 30.0
MAX_AUDIO_START = 24 * 3600.0


@dataclass(frozen=True)
class VideoSettings:
    resolution: str = "1080p"
    fps: int = 24
    codec: str = "h264"
    hardware: str = "auto"
    quality: int = 20
    fit: str = "pad"
    ffmpeg_path: str = ""
    # Optional music: trimmed to the video length with a fade-out, or padded
    # with silence when shorter. The audio file is only read.
    audio_path: str = ""
    # Seconds skipped at the start of the music file (trims its intro).
    audio_start: float = 0.0
    # Fade lengths in seconds at the start/end of the video; 0 disables a fade.
    audio_fade_in: float = 0.0
    audio_fade_out: float = AUDIO_FADE_SECONDS
    # 10-bit output needs H.265 (HEVC Main 10) and keeps smoother dark gradients.
    bit_depth: int = 8
    # Which part survives "crop": 0 keeps the top/left, 0.5 the centre, 1 the bottom/right.
    crop_position: float = 0.5
    # Region of the source frame kept in the video, normalized to the frame as
    # (left, top, width, height); None keeps the whole frame. It is applied
    # before the frame is fitted to the output resolution.
    crop_rect: tuple | None = None
    # Shape chosen for crop_rect in the viewer ("16:9", "original"...); "" with no crop.
    crop_aspect: str = ""

    def __post_init__(self):
        if self.crop_rect is not None:
            rect = self.crop_rect
            if (not isinstance(rect, (list, tuple)) or len(rect) != 4 or
                    any(type(value) not in (int, float) or not math.isfinite(value) for value in rect)):
                raise ValueError("Video crop must be four numbers: left, top, width, height")
            left, top, width, height = (float(value) for value in rect)
            if (left < 0 or top < 0 or width < MIN_CROP_FRACTION or height < MIN_CROP_FRACTION
                    or left + width > 1 + 1e-9 or top + height > 1 + 1e-9):
                raise ValueError("Video crop must lie inside the frame")
            object.__setattr__(self, "crop_rect", (left, top, width, height))
        if not isinstance(self.crop_aspect, str) or self.crop_aspect not in CROP_ASPECT_NAMES:
            raise ValueError(f"Unsupported crop shape: {self.crop_aspect!r}")
        if (self.crop_rect is None) != (self.crop_aspect == ""):
            raise ValueError("Video crop region and crop shape must be set together")
        for name, choices in (("resolution", _RESOLUTIONS), ("codec", {"h264", "h265"}),
                              ("hardware", {"auto", "nvenc", "amf", "cpu"}), ("fit", {"pad", "crop"})):
            value = getattr(self, name)
            if not isinstance(value, str) or value not in choices:
                raise ValueError(f"Unsupported video {name}: {value!r}")
        if type(self.fps) is not int or not MIN_FPS <= self.fps <= MAX_FPS:
            raise ValueError(f"Video FPS must be an integer from {MIN_FPS} to {MAX_FPS}")
        if type(self.quality) is not int or not 0 <= self.quality <= 51:
            raise ValueError("Video quality must be an integer from 0 to 51")
        if type(self.bit_depth) is not int or self.bit_depth not in (8, 10):
            raise ValueError("Video bit depth must be 8 or 10")
        if self.bit_depth == 10 and self.codec != "h265":
            raise ValueError("10-bit video requires the H.265 codec")
        if (type(self.crop_position) not in (int, float) or not math.isfinite(self.crop_position)
                or not 0 <= self.crop_position <= 1):
            raise ValueError("Video crop position must be from 0 to 1")
        if not isinstance(self.ffmpeg_path, str) or "\0" in self.ffmpeg_path:
            raise ValueError("Invalid FFmpeg executable path")
        if not isinstance(self.audio_path, str) or "\0" in self.audio_path:
            raise ValueError("Invalid music file path")
        if self.audio_path and Path(self.audio_path).suffix.lower() not in AUDIO_EXTENSIONS:
            raise ValueError("Music must be MP3, WAV, M4A, AAC, FLAC, OGG or Opus")
        for name, maximum in (("audio_start", MAX_AUDIO_START), ("audio_fade_in", MAX_AUDIO_FADE),
                              ("audio_fade_out", MAX_AUDIO_FADE)):
            value = getattr(self, name)
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= maximum:
                raise ValueError(f"Music {name.removeprefix('audio_').replace('_', ' ')} must be "
                                 f"from 0 to {maximum:g} seconds")

    @property
    def dimensions(self):
        """Output (width, height), or None for "source" until the frames are known."""
        return _RESOLUTIONS[self.resolution]

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise ValueError("Invalid video settings")
        try:
            return cls(**data)
        except TypeError as error:
            raise ValueError("Invalid video settings") from error


@dataclass(frozen=True)
class VideoCapabilities:
    ffmpeg_path: str
    encoders: list[str]


@dataclass(frozen=True)
class VideoResult:
    path: str
    encoder: str
    frame_count: int
    warnings: list[str]


class FFmpegError(RuntimeError):
    """An encoder/process failure eligible for Auto's CPU retry."""


def _check_cancel(cancel):
    if cancel.is_set():
        raise Cancelled()


def _subprocess_options():
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


def bundled_ffmpeg():
    """ffmpeg.exe shipped with AstroLapse, or None.

    A PyInstaller build keeps it in ``ffmpeg`` beside AstroLapse.exe; the
    portable install keeps it in ``ffmpeg`` beside main.py and the
    ``astrolapse`` package. A source checkout normally has neither, so it uses PATH.
    """
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
    else:
        base = Path(__file__).resolve().parents[2]
    candidate = base / "ffmpeg" / "ffmpeg.exe"
    return str(candidate) if candidate.is_file() else None


def _resolve_ffmpeg(configured):
    """The configured FFmpeg executable, else the bundled copy, else ffmpeg on PATH."""
    if not isinstance(configured, str) or "\0" in configured:
        raise ValueError("Invalid FFmpeg executable path")
    candidate = shutil.which(configured) if configured else (bundled_ffmpeg() or shutil.which("ffmpeg"))
    if not candidate:
        raise FileNotFoundError("FFmpeg was not found. Install FFmpeg on PATH or select ffmpeg.exe")
    path = Path(candidate).resolve()
    # Windows batch files can involve cmd.exe even with shell=False.
    if os.name == "nt" and path.suffix.lower() != ".exe":
        raise ValueError("Select the FFmpeg .exe executable, not a batch/script file")
    return str(path)


def _stop_process(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)


def detect_capabilities(ffmpeg_path="", cancel=None):
    """List advertised video encoders; this does not prove GPU/driver usability."""
    cancel = cancel if cancel is not None else Event()
    _check_cancel(cancel)
    executable = _resolve_ffmpeg(ffmpeg_path)
    process = subprocess.Popen([executable, "-hide_banner", "-encoders"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        **_subprocess_options())
    deadline = time.monotonic() + _PROBE_SECONDS
    try:
        while True:
            _check_cancel(cancel)
            if time.monotonic() > deadline:
                raise FFmpegError("FFmpeg encoder detection timed out")
            try:
                output, error = process.communicate(timeout=0.1)
                break
            except subprocess.TimeoutExpired:
                continue
        if process.returncode:
            raise FFmpegError("FFmpeg encoder detection failed: " + error.decode("utf-8", "replace")[-4000:])
        encoders = []
        for line in output.decode("utf-8", "replace").splitlines():
            parts = line.split()
            if len(parts) >= 2 and len(parts[0]) == 6 and parts[0].startswith("V") and parts[1] != "=":
                encoders.append(parts[1])
        return VideoCapabilities(executable, sorted(set(encoders)))
    finally:
        _stop_process(process)
        for pipe in (process.stdout, process.stderr):
            if pipe:
                pipe.close()


def _audio_source(audio_path, destination):
    audio = Path(audio_path).resolve()
    if not audio.is_file():
        raise ValueError(f"Music file does not exist: {audio}")
    if audio == destination:
        raise ValueError("Video output cannot overwrite the music file")
    return audio


def probe_audio(ffmpeg_path, audio_path, cancel):
    """Decode the first half second of the first audio stream; ValueError if unreadable.

    A bad music file is a user input error, so it must not look like an encoder
    failure that would trigger Auto's CPU retry.
    """
    executable = _resolve_ffmpeg(ffmpeg_path)
    process = subprocess.Popen([executable, "-hide_banner", "-nostdin", "-v", "error",
        "-i", str(audio_path), "-map", "0:a:0", "-t", "0.5", "-f", "null", "-"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        **_subprocess_options())
    deadline = time.monotonic() + _PROBE_SECONDS
    try:
        while True:
            _check_cancel(cancel)
            if time.monotonic() > deadline:
                raise ValueError("Reading the music file timed out")
            try:
                _, error = process.communicate(timeout=0.1)
                break
            except subprocess.TimeoutExpired:
                continue
        if process.returncode:
            detail = error.decode("utf-8", "replace").strip()[-1000:]
            raise ValueError(f"Cannot read an audio stream from {Path(audio_path).name}: {detail}")
    finally:
        _stop_process(process)
        if process.stderr:
            process.stderr.close()


ENCODERS = {
    "h264": {"nvenc": "h264_nvenc", "amf": "h264_amf", "cpu": "libx264"},
    "h265": {"nvenc": "hevc_nvenc", "amf": "hevc_amf", "cpu": "libx265"},
}


def is_hardware_encoder(encoder):
    return encoder.endswith(("_nvenc", "_amf"))


def _encoder_candidates(settings, capabilities):
    """Auto tries NVIDIA, then AMD, then CPU; FFmpeg advertising an encoder does
    not mean this machine has that GPU, so failures fall through at render time."""
    names = ENCODERS[settings.codec]
    advertised = set(capabilities.encoders)
    order = ("nvenc", "amf", "cpu") if settings.hardware == "auto" else (settings.hardware,)
    candidates = [names[kind] for kind in order if names[kind] in advertised]
    if not candidates:
        raise FFmpegError(f"This FFmpeg build has no requested {settings.codec}/{settings.hardware} encoder")
    return candidates


def _encoder_threads():
    """CPU encoder threads: most of the machine, leaving room for the GUI and frame preparation."""
    return max(4, min(16, (os.cpu_count() or 4) - 2))


def _pixel_format(settings, encoder):
    """Encoder input format: 8-bit 4:2:0, or 10-bit 4:2:0 in the layout the encoder accepts."""
    if settings.bit_depth == 8:
        return "yuv420p"
    return "p010le" if is_hardware_encoder(encoder) else "yuv420p10le"


def _command(executable, output, settings, encoder, frame_count, dimensions=None):
    width, height = dimensions or settings.dimensions
    pixel_format = _pixel_format(settings, encoder)
    command = [executable, "-hide_banner", "-loglevel", "error", "-nostats", "-nostdin",
        "-progress", "pipe:1", "-y", "-f", "rawvideo", "-pixel_format",
        "rgb24" if settings.bit_depth == 8 else "rgb48le",
        "-video_size", f"{width}x{height}", "-framerate", str(settings.fps),
        "-color_primaries", "bt709", "-color_trc", "iec61966-2-1", "-color_range", "pc",
        "-i", "pipe:0"]
    duration = frame_count / settings.fps
    if settings.audio_path:
        if settings.audio_start:
            # Input seek: the video's audio begins this far into the music.
            command += ["-ss", f"{settings.audio_start:.6f}"]
        command += ["-i", settings.audio_path, "-map", "0:v:0", "-map", "1:a:0"]
    else:
        command += ["-an"]
    command += ["-vf", f"scale=in_range=full:out_range=limited:out_color_matrix=bt709,format={pixel_format}",
        "-c:v", encoder]
    if settings.bit_depth == 10:
        command += ["-profile:v", "main10"]
        if encoder == "hevc_amf":
            command += ["-bitdepth", "10"]
    if encoder.endswith("_nvenc"):
        command += ["-preset", "p4"]
        if settings.quality == 0:
            # NVENC CQ=0 means automatic, not maximum quality.
            command += ["-rc", "constqp", "-qp", "0"]
        else:
            command += ["-rc", "vbr", "-cq", str(settings.quality), "-b:v", "0"]
    elif encoder.endswith("_amf"):
        # Constant QP at the requested quality; AMF has no CRF equivalent.
        qp = str(settings.quality)
        command += ["-quality", "quality", "-rc", "cqp", "-qp_i", qp, "-qp_p", qp]
        if encoder == "h264_amf":
            command += ["-qp_b", qp]
    else:
        threads = _encoder_threads()
        command += ["-preset", "medium", "-crf", str(settings.quality), "-threads", str(threads)]
        if encoder == "libx265":
            command += ["-x265-params", f"pools={threads}:log-level=error"]
    if settings.codec == "h265":
        command += ["-tag:v", "hvc1"]
    if settings.audio_path:
        # apad fills short music with silence; -t ends long music with the video.
        filters = ["apad"]
        fade_in = min(settings.audio_fade_in, duration)
        if fade_in > 0:
            filters.append(f"afade=t=in:st=0:d={fade_in:.6f}")
        fade_out = min(settings.audio_fade_out, duration)
        if fade_out > 0:
            filters.append(f"afade=t=out:st={max(0.0, duration - fade_out):.6f}:d={fade_out:.6f}")
        command += ["-c:a", "aac", "-b:a", AUDIO_BITRATE, "-af", ",".join(filters),
            "-t", f"{duration:.6f}"]
    command += ["-pix_fmt", pixel_format, "-color_primaries", "bt709",
        "-color_trc", "iec61966-2-1", "-colorspace", "bt709", "-color_range", "tv",
        "-fps_mode", "passthrough", "-frames:v", str(frame_count),
        "-movflags", "+faststart", "-f", "mp4", str(output)]
    return command


def crop_box(size, rect):
    """Integer source box (left, top, right, bottom) for a normalized crop rectangle.

    The rectangle is relative to the frame, so frames of slightly different
    sizes (or a reduced preview) all keep the same part of the picture.
    """
    width, height = size
    if rect is None:
        return 0, 0, width, height
    left = min(width - 1, max(0, round(rect[0] * width)))
    top = min(height - 1, max(0, round(rect[1] * height)))
    right = max(left + 1, min(width, round((rect[0] + rect[2]) * width)))
    bottom = max(top + 1, min(height, round((rect[1] + rect[3]) * height)))
    return left, top, right, bottom


def _fit_box(size, dimensions, fit, position):
    """Return (source box, output size, paste offset) mapping a frame into the video frame.

    crop: the largest source region with the output's aspect ratio, placed by
    position along the axis that has excess. pad: the whole source, centred.
    """
    width, height = size
    out_width, out_height = dimensions
    if fit == "crop":
        scale = max(out_width / width, out_height / height)
        crop_width, crop_height = min(width, out_width / scale), min(height, out_height / scale)
        left, top = (width - crop_width) * position, (height - crop_height) * position
        return (left, top, left + crop_width, top + crop_height), (out_width, out_height), (0, 0)
    scale = min(out_width / width, out_height / height)
    fitted = (max(1, min(out_width, round(width * scale))), max(1, min(out_height, round(height * scale))))
    return ((0, 0, width, height), fitted,
            ((out_width - fitted[0]) // 2, (out_height - fitted[1]) // 2))


def _prepare_frame_16(source, ev, dimensions, fit, position, raw_settings=None, cancel=None, region=None):
    """One little-endian RGB48 frame for 10-bit output.

    16-bit sources keep their precision; 8-bit sources are corrected into
    16-bit so the correction and the resize add no 8-bit rounding of their own.
    Channels are resampled as float because Pillow has no 16-bit RGB mode.
    """
    decoded = (load_source(source, raw_settings=raw_settings, cancel=cancel) if is_raw(source)
               else load_source(source))
    pixels = decoded.pixels
    if pixels.dtype == np.uint8:
        pixels = exposure_lut_8_to_16(ev)[pixels]
    else:
        pixels = apply_exposure(pixels, ev)
    if region is not None:
        left, top, right, bottom = crop_box((pixels.shape[1], pixels.shape[0]), region)
        pixels = pixels[top:bottom, left:right]
    if pixels.ndim == 2:
        pixels = np.repeat(pixels[:, :, None], 3, axis=2)
    box, size, offset = _fit_box((pixels.shape[1], pixels.shape[0]), dimensions, fit, position)
    frame = np.zeros((dimensions[1], dimensions[0], 3), dtype="<u2")
    for channel in range(3):
        plane = Image.fromarray(pixels[:, :, channel].astype(np.float32), "F")
        resized = np.asarray(plane.resize(size, Image.Resampling.LANCZOS, box=box))
        frame[offset[1]:offset[1] + size[1], offset[0]:offset[0] + size[0], channel] = np.rint(
            np.clip(resized, 0, 65535))
    return frame.tobytes()


def _prepare_frame(source, ev, dimensions, fit, raw_settings=None, cancel=None, position=0.5, region=None):
    """Correct source precision, then quantize/fit a single RGB24 video frame."""
    if is_pillow_source(source):
        image = load_corrected_rgb(source, ev)
    else:
        decoded = (load_source(source, raw_settings=raw_settings, cancel=cancel) if is_raw(source)
                   else load_source(source))
        pixels = apply_exposure(decoded.pixels, ev)
        if pixels.dtype.itemsize == 2:
            display = np.empty(pixels.shape, dtype=np.uint8)
            rows = max(1, 1_048_576 // int(np.prod(pixels.shape[1:])))
            for start in range(0, len(pixels), rows):
                block = pixels[start:start + rows].astype(np.uint32)
                display[start:start + rows] = ((block + 128) // 257).astype(np.uint8)
            pixels = display
        image = Image.fromarray(pixels).convert("RGB")
    if region is not None:
        image = image.crop(crop_box(image.size, region))
    if fit == "crop":
        return ImageOps.fit(image, dimensions, method=Image.Resampling.LANCZOS,
                            centering=(position, position)).tobytes()
    fitted = ImageOps.contain(image, dimensions, method=Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", dimensions, (0, 0, 0))
    canvas.paste(fitted, ((dimensions[0] - fitted.width) // 2, (dimensions[1] - fitted.height) // 2))
    return canvas.tobytes()


# Parallel frame preparation: Pillow/NumPy release the GIL in JPEG decode,
# LUT indexing and LANCZOS resampling. RAW frames are far larger in memory
# (16-bit full resolution), so fewer are prepared at once. A CPU encoder needs
# the cores itself, so it keeps the smaller pool.
_PREPARE_WORKERS = 8
_CPU_ENCODE_PREPARE_WORKERS = 4
_RAW_PREPARE_WORKERS = 2


def _prepare_limits(sources, hardware_encoder=True, bit_depth=8):
    """Return (pool workers, frames submitted ahead of the writer, including the next one)."""
    # 16-bit frames for 10-bit output are twice the size, so fewer are in flight.
    limit = (_RAW_PREPARE_WORKERS if any(is_raw(source) for source in sources) else
             _PREPARE_WORKERS if hardware_encoder and bit_depth == 8 else _CPU_ENCODE_PREPARE_WORKERS)
    workers = max(1, min(limit, (os.cpu_count() or 2) - 1, len(sources)))
    return workers, workers + 2


def _run_attempt(executable, output, settings, encoder, sources, signatures, corrections,
                 cancel, progress, raw_settings=None, dimensions=None):
    """Supervise the child while one bounded writer and two readers handle pipes.

    The writer feeds frames strictly in order while a small pool prepares the
    next few frames in parallel (bounded RAM). Killing the child unblocks a
    writer in pipe.write. Source decode itself is not interruptible, so teardown
    joins the pool and threads before returning to avoid live workers.
    """
    dimensions = dimensions or settings.dimensions
    process = subprocess.Popen(_command(executable, output, settings, encoder, len(sources), dimensions),
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        bufsize=0, **_subprocess_options())
    stop, writer_done = Event(), Event()
    notices = Queue(maxsize=128)
    errors, stderr = [], deque(maxlen=64)
    encoded, sent, activity, preparing = [0], [0], [time.monotonic()], [False]

    def notice(message):
        try:
            notices.put_nowait(message)
        except Full:
            pass

    def prepare(index):
        # Runs on a pool worker; exceptions surface in frame order via the future.
        if stop.is_set() or cancel.is_set():
            return None
        source = sources[index]
        if source_signature(source) != signatures[index]:
            raise ValueError(f"Source changed before render: {source.name}; analyze again")
        options = {"region": settings.crop_rect} if settings.crop_rect is not None else {}
        if settings.bit_depth == 10:
            frame = _prepare_frame_16(source, corrections[index], dimensions, settings.fit,
                                      settings.crop_position, raw_settings=raw_settings, cancel=cancel,
                                      **options)
        else:
            if is_raw(source):
                options.update(raw_settings=raw_settings, cancel=cancel)
            if settings.crop_position != 0.5:
                options["position"] = settings.crop_position
            frame = _prepare_frame(source, corrections[index], dimensions, settings.fit, **options)
        if source_signature(source) != signatures[index]:
            raise ValueError(f"Source changed during render: {source.name}; analyze again")
        return frame

    def write_frames():
        workers, in_flight = _prepare_limits(sources, is_hardware_encoder(encoder), settings.bit_depth)
        pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="AstroLapse video frame")
        pending = deque()
        submitted = 0
        try:
            for index in range(len(sources)):
                if stop.is_set() or cancel.is_set():
                    break
                # Frames are prepared ahead in parallel but always consumed in
                # order. While a frame is written, in_flight - 1 later frames
                # are queued, being prepared or waiting, which bounds RAM.
                while submitted < len(sources) and len(pending) < in_flight:
                    pending.append(pool.submit(prepare, submitted))
                    submitted += 1
                preparing[0] = True
                notice(f"Preparing frame {index + 1}/{len(sources)} via {encoder}")
                future = pending.popleft()
                while not future.done() and not (stop.is_set() or cancel.is_set()):
                    wait((future,), timeout=0.05)
                if not future.done():
                    break
                frame = future.result()
                activity[0] = time.monotonic()
                preparing[0] = False
                if frame is None or stop.is_set() or cancel.is_set():
                    break
                # Raw FileIO may perform a short write; feed every byte in order.
                view = memoryview(frame)
                while view:
                    if stop.is_set() or cancel.is_set():
                        break
                    try:
                        written = process.stdin.write(view)
                    except OSError as error:
                        # Windows may report a closed child pipe as generic
                        # OSError rather than BrokenPipeError. It is an encoder
                        # failure, unlike an OSError reading a source image.
                        raise BrokenPipeError("FFmpeg closed its input pipe") from error
                    if not written:
                        raise BrokenPipeError("FFmpeg closed its input")
                    view = view[written:]
                    activity[0] = time.monotonic()
                if view:
                    break
                sent[0] = index + 1
        except Exception as error:
            errors.append(error)
        finally:
            preparing[0] = False
            # Queued frames are dropped; running decodes are not interruptible,
            # so wait for them: no pool worker outlives this attempt.
            for future in pending:
                future.cancel()
            pool.shutdown(wait=True)
            try:
                process.stdin.close()
            except OSError:
                pass
            writer_done.set()

    def read_progress():
        for line in iter(lambda: process.stdout.readline(8192), b""):
            activity[0] = time.monotonic()
            text = line.decode("utf-8", "replace").strip()
            if text.startswith("frame="):
                try:
                    encoded[0] = int(text.partition("=")[2])
                except ValueError:
                    continue
                notice(f"Encoding via {encoder}")

    def read_errors():
        for line in iter(lambda: process.stderr.readline(8192), b""):
            activity[0] = time.monotonic()
            stderr.append(line.decode("utf-8", "replace").rstrip())

    threads = [Thread(target=write_frames, name="AstroLapse video input"),
               Thread(target=read_progress, name="AstroLapse video progress"),
               Thread(target=read_errors, name="AstroLapse video errors")]
    for thread in threads:
        thread.start()
    failed = True
    try:
        while True:
            _check_cancel(cancel)
            while True:
                try:
                    message = notices.get_nowait()
                except Empty:
                    break
                progress(min(encoded[0], len(sources)), len(sources), message)
            if errors and not isinstance(errors[0], (BrokenPipeError, OSError)):
                raise errors[0]
            if errors and writer_done.is_set() and process.poll() is None:
                # A file/decode error must not leave a child waiting on input.
                _stop_process(process)
            if process.poll() is not None:
                break
            if not preparing[0] and time.monotonic() - activity[0] > _STALL_SECONDS:
                raise FFmpegError("FFmpeg stopped making progress; render was terminated")
            cancel.wait(0.05)
        failed = False
    finally:
        stop.set()
        if failed or process.poll() is None:
            _stop_process(process)
        # Closing/terminating the consumer releases a blocked pipe writer.
        for thread in threads:
            thread.join()
        for pipe in (process.stdin, process.stdout, process.stderr):
            if pipe and not pipe.closed:
                pipe.close()
    _check_cancel(cancel)
    if errors and not isinstance(errors[0], BrokenPipeError):
        raise errors[0]
    if process.returncode or errors:
        detail = "\n".join(stderr)[-8000:] or "FFmpeg closed the input pipe"
        raise FFmpegError(f"{encoder} failed (exit {process.returncode}): {detail}")
    if sent[0] != len(sources) or encoded[0] != len(sources):
        raise FFmpegError(f"FFmpeg frame count mismatch: supplied {sent[0]}, encoded {encoded[0]}, expected {len(sources)}")
    if not output.is_file() or output.stat().st_size == 0:
        raise FFmpegError("FFmpeg did not produce a video")
    progress(len(sources), len(sources), f"Finalizing {encoder} video")


def _destination(output_path, sources):
    requested = Path(output_path).absolute()
    if requested.suffix.lower() != ".mp4":
        raise ValueError("Video output must use the .mp4 extension")
    if os.path.lexists(requested):
        raise FileExistsError("Video output already exists; choose a new filename")
    parent = requested.parent.resolve(strict=True)
    if not parent.is_dir():
        raise ValueError("Video output parent must be an existing folder")
    destination = parent / requested.name
    if destination in sources:
        raise ValueError("Video output cannot overwrite a source image")
    return destination


def _source_dimensions(sources, raw_settings, cancel, region=None):
    """Even output size taken from the first frame, or from its crop region
    when one is set (4:2:0 video needs even sides)."""
    try:
        width, height = (image_dimensions(sources[0], raw_settings, cancel) if is_raw(sources[0])
                         else image_dimensions(sources[0]))
    except Cancelled:
        raise
    except Exception as error:
        raise ValueError(f"Cannot read the size of {sources[0].name}: {error}") from error
    left, top, right, bottom = crop_box((width, height), region)
    width, height = right - left, bottom - top
    width, height = width // 2 * 2, height // 2 * 2
    if not 16 <= width <= _MAX_SOURCE_SIDE or not 16 <= height <= _MAX_SOURCE_SIDE:
        raise ValueError(f"Source size {width}x{height} cannot be used as a video size; "
                         "choose a fixed resolution")
    return width, height


def render_video(paths, analysis, deflicker_settings, output_path, video_settings,
                 cancel: Event, progress=lambda *args: None, raw_settings=None):
    """Render every source frame, publishing only a complete new MP4.

    Auto tries advertised NVENC, then AMF, then CPU, restarting from frame 1 on a process
    failure. Source/decode failures and cancellation never trigger a retry.
    Output is 8-bit (or, for H.265, optionally 10-bit) YUV420 with BT.709
    primaries/matrix and preserved sRGB transfer.
    FFmpeg writes only an owned temporary file; caller destinations are not passed
    to the subprocess and are never overwritten.
    """
    _check_cancel(cancel)
    settings = VideoSettings.from_dict(video_settings.to_dict())
    correction_settings = DeflickerSettings.from_dict(deflicker_settings.to_dict())
    raw_settings = raw_settings or RawSettings()
    sources = [Path(path).resolve() for path in paths]
    if not sources:
        raise ValueError("No source frames to render")
    destination = _destination(output_path, sources)
    if analysis is None:
        raise ValueError("Analyze the sequence before rendering")
    validated = Analysis.from_dict(analysis.to_dict(), len(sources))
    if not validated.matches_sources(sources, raw_settings):
        raise ValueError("Source files changed; analyze again before rendering")
    corrections = calculate_corrections(validated, correction_settings)
    failed_frames = [i + 1 for i, (frame, ev, signature) in enumerate(
        zip(validated.frames, corrections, validated.signatures)) if frame.error or ev is None or signature is None]
    if failed_frames:
        raise ValueError("Cannot render failed or missing frames: " + ", ".join(map(str, failed_frames)))
    progress(0, len(sources), "Detecting FFmpeg encoders")
    capabilities = detect_capabilities(settings.ffmpeg_path, cancel)
    candidates = _encoder_candidates(settings, capabilities)
    if settings.audio_path:
        audio = _audio_source(settings.audio_path, destination)
        progress(0, len(sources), "Checking music file")
        probe_audio(capabilities.ffmpeg_path, audio, cancel)
        settings = VideoSettings.from_dict({**settings.to_dict(), "audio_path": str(audio)})
    dimensions = settings.dimensions or _source_dimensions(sources, raw_settings, cancel, settings.crop_rect)
    descriptor, name = tempfile.mkstemp(prefix=".astrolapse-video-", suffix=".mp4", dir=destination.parent)
    os.close(descriptor)
    temporary = Path(name).resolve()
    warnings = []
    try:
        for attempt, encoder in enumerate(candidates):
            _check_cancel(cancel)
            if not validated.matches_sources(sources, raw_settings):
                raise ValueError("Source files changed before rendering; analyze again")
            try:
                raw_options = {"raw_settings": raw_settings} if any(is_raw(p) for p in sources) else {}
                if dimensions != settings.dimensions:
                    raw_options["dimensions"] = dimensions
                _run_attempt(capabilities.ffmpeg_path, temporary, settings, encoder, sources,
                    validated.signatures, corrections, cancel, progress, **raw_options)
                break
            except FFmpegError as error:
                log.warning("Video attempt failed: %s", error)
                _check_cancel(cancel)
                if (settings.hardware != "auto" or not is_hardware_encoder(encoder) or
                        attempt + 1 == len(candidates)):
                    raise
                following = candidates[attempt + 1]
                warnings.append(f"{encoder} failed; falling back to {following}: {error}")
                progress(0, len(sources), f"{encoder} unavailable; restarting with {following}")
        _check_cancel(cancel)
        if not validated.matches_sources(sources, raw_settings):
            raise ValueError("Source files changed during render; analyze again")
        _check_cancel(cancel)
        if os.path.lexists(destination):
            raise FileExistsError("Video output appeared during render; nothing was overwritten")
        if os.name == "nt":
            temporary.rename(destination)
        else:
            # link() atomically refuses an existing destination on POSIX as well.
            os.link(temporary, destination)
            temporary.unlink()
        return VideoResult(str(destination), encoder, len(sources), warnings)
    finally:
        if temporary.exists():
            if temporary.parent != destination.parent or not temporary.name.startswith(".astrolapse-video-"):
                raise RuntimeError("Refusing to clean an unexpected video temporary path")
            temporary.unlink()
