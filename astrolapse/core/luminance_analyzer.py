"""Bounded source sampling and robust linear-light luminance analysis (no Qt)."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass
import logging
import os
from pathlib import Path
from threading import Event

import numpy as np
from PIL import Image
import tifffile

from .color_profile import check_pillow_image, check_tiff_page
from .sequence_manager import Cancelled
from .raw_decoder import RawSettings, decode_raw, is_raw

EPSILON = 1e-10
# Linear luminance below this is treated as black (about 0.8 of one 8-bit sRGB
# code value), and at or above CLIP_LEVEL as clipped. Neither carries exposure
# information, so the robust brightness statistic excludes both.
BLACK_FLOOR = 2.0 ** -12
CLIP_LEVEL = 0.99
# Version 1 measured every pixel with a 1e-10 floor, which made brightness
# depend on how many pixels were pure black. Version 2 sampled fully decoded
# JPEGs; version 3 samples JPEGs decoded at a reduced DCT scale (on a real
# 206-frame 4096x2731 sequence: |dEV| max 0.006, mean 0.003, nearly a constant
# offset). Older analyses load but must be redone before correction.
METRIC_VERSION = 3
SUPPORTED_METRIC_VERSIONS = (1, 2, METRIC_VERSION)
# Reduced-scale JPEG decoding keeps at least this many source pixels per grid
# sample on each axis (see _draft).
DRAFT_OVERSAMPLE = 2
# Frames analyzed concurrently: Pillow/libjpeg, tifffile and NumPy release the
# GIL for most of the work. RAW decodes are larger, so fewer run at once.
ANALYSIS_WORKERS = 4
RAW_ANALYSIS_WORKERS = 2
log = logging.getLogger(__name__)


def source_signature(path):
    try:
        stat = Path(path).stat()
        return [stat.st_size, stat.st_mtime_ns]
    except OSError:
        return None


def srgb_to_linear(values):
    """Decode normalized sRGB values without quantizing high-bit-depth samples."""
    values = np.asarray(values, dtype=np.float64)
    return np.where(values <= 0.04045, values / 12.92,
                    ((values + 0.055) / 1.055) ** 2.4)


def _sample(data, max_side):
    # Centered, uniformly spaced samples bound working arrays, not TIFF decoding.
    height, width = data.shape[:2]
    ys = ((np.arange(min(height, max_side)) + 0.5) * height / min(height, max_side)).astype(int)
    xs = ((np.arange(min(width, max_side)) + 0.5) * width / min(width, max_side)).astype(int)
    return data[ys[:, None], xs]


def _draft(image, max_side):
    """Let libjpeg decode at a reduced DCT scale (1/2, 1/4 or 1/8) when allowed.

    The decoded raster keeps at least DRAFT_OVERSAMPLE pixels per sample on
    each axis, so every grid sample is an average of nearby pixels rather
    than a single point; Pillow never upscales and ignores this for non-JPEG.
    """
    width, height = image.size
    image.draft(image.mode, (min(width, DRAFT_OVERSAMPLE * min(width, max_side)),
                             min(height, DRAFT_OVERSAMPLE * min(height, max_side))))


def load_luminance(path: Path, max_side=512, raw_settings=None, cancel=None):
    """Sample RGB/grayscale 8/16-bit sources, assuming an sRGB transfer function.

    Colour metadata is checked exactly as for correction, so a non-sRGB profile
    fails at analysis rather than at export; accepted sRGB profiles need no
    conversion. Transparency and other TIFF color spaces are rejected rather
    than measuring invisible or misinterpreted data.
    EXIF orientation does not change whole-frame statistics.
    """
    if type(max_side) is not int or max_side < 1:
        raise ValueError("max_side must be a positive integer")
    if is_raw(path):
        # Half-size LibRaw output keeps the export colour/tone pipeline at a
        # quarter of the pixels; whole-frame statistics are unaffected.
        data = _sample(decode_raw(path, raw_settings, cancel, half_size=True),
                       max_side).astype(np.float64) / 65535
    elif path.suffix.lower() in {".tif", ".tiff"}:
        with tifffile.TiffFile(path) as tif:
            page = tif.pages[0]
            if page.photometric not in {0, 1, 2} or page.extrasamples:
                raise ValueError("Analysis requires opaque grayscale or RGB TIFF")
            check_tiff_page(page)
            data = page.asarray()
            if page.planarconfig == 2 and data.ndim == 3:
                data = np.moveaxis(data, 0, -1)
            if data.dtype not in (np.dtype("uint8"), np.dtype("uint16")):
                raise ValueError("Analysis requires unsigned 8/16-bit TIFF")
            maximum = np.iinfo(data.dtype).max
            data = _sample(data, max_side).astype(np.float64) / maximum
            if page.photometric == 0:
                data = 1.0 - data
    else:
        with Image.open(path) as image:
            if image.mode not in {"RGB", "L", "1", "P"} or "transparency" in image.info:
                raise ValueError("Analysis requires opaque 8-bit RGB/grayscale JPEG or PNG")
            check_pillow_image(image)
            _draft(image, max_side)
            data = _sample(np.asarray(image.convert("RGB")), max_side).astype(np.float64) / 255
    linear = srgb_to_linear(data)
    if linear.ndim == 2:
        return linear
    if linear.ndim != 3 or linear.shape[2] != 3:
        raise ValueError("Unsupported image channel layout")
    return linear @ np.array([0.2126, 0.7152, 0.0722])


@dataclass
class FrameStatistics:
    brightness: float | None = None
    mean: float | None = None
    median: float | None = None
    p10: float | None = None
    p90: float | None = None
    dark_fraction: float | None = None
    clipped_fraction: float | None = None
    error: str = ""


def measure_luminance(luminance):
    values = np.asarray(luminance, dtype=np.float64).ravel()
    if not values.size or not np.all(np.isfinite(values)) or np.any((values < 0) | (values > 1)):
        raise ValueError("Luminance samples must be finite values in [0, 1]")
    # Pure black and clipped pixels do not scale with exposure; including them
    # made the statistic follow their count instead of the scene brightness.
    signal = values[(values > BLACK_FLOOR) & (values < CLIP_LEVEL)]
    if signal.size < max(16, values.size // 100):
        signal = np.clip(values, BLACK_FLOOR, 1.0)
    logs = np.sort(np.log2(signal))
    trim = int(logs.size * 0.1)
    trimmed = logs[trim:logs.size - trim] if trim else logs
    return FrameStatistics(
        brightness=float(2 ** np.mean(trimmed)), mean=float(np.mean(values)),
        median=float(np.median(values)), p10=float(np.percentile(values, 10)),
        p90=float(np.percentile(values, 90)),
        dark_fraction=float(np.mean(values <= BLACK_FLOOR)),
        clipped_fraction=float(np.mean(values >= CLIP_LEVEL)))


def validate_window(window):
    if type(window) is not int or not 3 <= window <= 501 or window % 2 != 1:
        raise ValueError("Smoothing window must be an odd integer from 3 to 501")


def smooth_brightness(values, window=21):
    """Gaussian local linear fits in EV, with robust residual reweighting.

    Fits use truncated neighborhoods at boundaries, preserving linear EV ramps.
    Missing entries split the curve into independent segments; no gap is filled.
    """
    validate_window(window)
    result = [None] * len(values)
    start = 0
    while start < len(values):
        if values[start] is None:
            start += 1
            continue
        end = start
        while end < len(values) and values[end] is not None:
            end += 1
        segment = np.asarray(values[start:end], dtype=np.float64)
        if not np.all(np.isfinite(segment)) or np.any(segment < 0):
            raise ValueError("Brightness must be finite and nonnegative")
        ev = np.log2(np.maximum(segment, EPSILON))
        radius = window // 2
        for i in range(len(ev)):
            lo, hi = max(0, i - radius), min(len(ev), i + radius + 1)
            x = np.arange(lo, hi, dtype=float) - i
            y = ev[lo:hi]
            base = np.exp(-0.5 * (x / max(window / 6, 1)) ** 2)
            weights = base.copy()
            design = np.column_stack((np.ones(len(x)), x))
            for iteration in range(4):
                root = np.sqrt(weights)
                coefficients = np.linalg.lstsq(design * root[:, None], y * root, rcond=None)[0]
                if iteration == 3 or len(y) < 3:
                    break
                residual = y - design @ coefficients
                # Include uncentered residual magnitude: alternating two-level
                # flicker can have zero centered MAD despite real variation.
                scale = max(1.4826 * float(np.median(np.abs(residual - np.median(residual)))),
                            1.4826 * float(np.median(np.abs(residual))), 1e-6)
                normalized = residual / (4.685 * scale)
                candidate = base * np.where(np.abs(normalized) < 1, (1 - normalized ** 2) ** 2, 0)
                if np.count_nonzero(candidate) < 2:
                    break
                weights = candidate
            result[start + i] = float(np.clip(2 ** coefficients[0], EPSILON, 1))
        start = end
    return result


@dataclass
class Analysis:
    frames: list[FrameStatistics]
    target: list[float | None]
    signatures: list
    window: int = 21
    raw_settings_key: str | None = None
    metric_version: int = METRIC_VERSION

    def matches_sources(self, paths, raw_settings=None):
        """Also False for analyses measured with an outdated brightness metric."""
        key = (raw_settings or RawSettings()).cache_key() if any(is_raw(p) for p in paths) else None
        return (self.metric_version == METRIC_VERSION and len(paths) == len(self.frames) and self.raw_settings_key == key and
                self.signatures == [source_signature(p) for p in paths])

    def to_dict(self):
        return {"version": self.metric_version, "frames": [asdict(frame) for frame in self.frames],
                "target": self.target, "signatures": self.signatures, "window": self.window,
                "raw_settings_key": self.raw_settings_key}

    @classmethod
    def from_dict(cls, data, count):
        try:
            if data["version"] not in SUPPORTED_METRIC_VERSIONS:
                raise ValueError("Unsupported analysis version")
            validate_window(data["window"])
            raw_key = data.get("raw_settings_key")
            if raw_key is not None and (not isinstance(raw_key, str) or len(raw_key) != 64 or
                                       any(c not in "0123456789abcdef" for c in raw_key)):
                raise ValueError("Invalid RAW analysis fingerprint")
            frames = [FrameStatistics(**frame) for frame in data["frames"]]
            target, signatures = data["target"], data["signatures"]
            if not isinstance(target, list) or not isinstance(signatures, list):
                raise ValueError("Invalid analysis arrays")
            if len(frames) != count or len(target) != count or len(signatures) != count:
                raise ValueError("Analysis frame count mismatch")
            for frame, value, signature in zip(frames, target, signatures):
                if not isinstance(frame.error, str):
                    raise ValueError("Invalid frame error")
                stats = [getattr(frame, name) for name in (
                    "brightness", "mean", "median", "p10", "p90", "dark_fraction", "clipped_fraction")]
                if frame.error:
                    if any(v is not None for v in stats) or value is not None:
                        raise ValueError("Failed frames must have null statistics")
                elif any(type(v) not in (int, float) or not np.isfinite(v) or not 0 <= v <= 1
                         for v in [*stats, value]):
                    raise ValueError("Invalid luminance statistics")
                if signature is not None and (not isinstance(signature, list) or len(signature) != 2 or
                    any(type(v) is not int or v < 0 for v in signature)):
                    raise ValueError("Invalid source signature")
            return cls(frames, target, signatures, data["window"], raw_key, data["version"])
        except (KeyError, TypeError, OverflowError) as error:
            raise ValueError("Invalid saved analysis") from error


def _analyze_frame(path, settings, cancel):
    """Return (signature, statistics); per-frame failures become error entries."""
    if cancel.is_set():
        raise Cancelled()
    signature = source_signature(path)
    try:
        luminance = (load_luminance(path, raw_settings=settings, cancel=cancel) if is_raw(path)
                     else load_luminance(path))
        frame = measure_luminance(luminance)
        if signature != source_signature(path):
            raise ValueError("Source changed during analysis; analyze again")
        return signature, frame
    except Cancelled:
        raise
    except Exception as error:
        log.warning("Cannot analyze %s", path, exc_info=True)
        return signature, FrameStatistics(error=str(error))


def analyze_sequence(paths, cancel: Event, progress=lambda *args: None, window=21, raw_settings=None):
    """Analyze frames concurrently; results and progress callbacks stay in frame order.

    Progress is reported from the calling thread. A bounded number of frames is
    submitted ahead, and every worker has finished before this returns or raises.
    """
    validate_window(window)
    settings = raw_settings or RawSettings()
    sources = [Path(source) for source in paths]
    raw_key = settings.cache_key() if any(is_raw(path) for path in sources) else None
    limit = RAW_ANALYSIS_WORKERS if raw_key is not None else ANALYSIS_WORKERS
    workers = max(1, min(limit, os.cpu_count() or 1, len(sources)))
    frames, signatures = [], []
    pending = deque()
    submitted = 0
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="AstroLapse analysis")
    try:
        for index, path in enumerate(sources):
            if cancel.is_set():
                raise Cancelled()
            while submitted < len(sources) and len(pending) < 2 * workers:
                pending.append(pool.submit(_analyze_frame, sources[submitted], settings, cancel))
                submitted += 1
            future = pending.popleft()
            while not future.done():
                if cancel.is_set():
                    raise Cancelled()
                wait((future,), timeout=0.05)
            signature, frame = future.result()
            signatures.append(signature)
            frames.append(frame)
            progress(index + 1, len(sources), path.name)
    finally:
        for future in pending:
            future.cancel()
        pool.shutdown(wait=True)
    if cancel.is_set():
        raise Cancelled()
    target = smooth_brightness([frame.brightness for frame in frames], window)
    if cancel.is_set():
        raise Cancelled()
    if raw_key is not None and raw_key != settings.cache_key():
        raise ValueError("RAW processing profile changed during analysis; analyze again")
    return Analysis(frames, target, signatures, window, raw_key)
