"""Linear-light exposure correction with bounded intermediate arrays (no Qt)."""
from dataclasses import asdict, dataclass
import math
from pathlib import Path

import numpy as np
from PIL import Image
import tifffile

from .luminance_analyzer import EPSILON
from .raw_decoder import decode_raw, is_raw


@dataclass
class DeflickerSettings:
    enabled: bool = True
    strength: float = 1.0
    ev_limit: float = 2.0

    def __post_init__(self):
        if type(self.enabled) is not bool:
            raise ValueError("Deflicker enabled must be a boolean")
        for name, maximum in (("strength", 1.0), ("ev_limit", 10.0)):
            value = getattr(self, name)
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= maximum:
                raise ValueError(f"Deflicker {name} must be finite and within [0, {maximum:g}]")

    def to_dict(self):
        self.__post_init__()
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise ValueError("Invalid deflicker settings")
        try:
            return cls(**data)
        except TypeError as error:
            raise ValueError("Invalid deflicker settings") from error


def calculate_corrections(analysis, settings: DeflickerSettings):
    """Limit raw target/measured EV first, then scale by deflicker strength.

    Failed frames retain None. Black frames at the numerical analysis floor have
    zero correction: no detail can be inferred from an absent signal.
    """
    settings.__post_init__()
    if len(analysis.frames) != len(analysis.target):
        raise ValueError("Analysis target length does not match frames")
    corrections = []
    for frame, target in zip(analysis.frames, analysis.target):
        original = frame.brightness
        if frame.error or original is None or target is None:
            corrections.append(None)
            continue
        if any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1
               for v in (original, target)):
            raise ValueError("Luminance must be finite and within [0, 1]")
        if not settings.enabled or settings.strength == 0 or original <= EPSILON:
            corrections.append(0.0)
            continue
        raw = math.log2(max(target, EPSILON)) - math.log2(max(original, EPSILON))
        corrections.append(float(np.clip(raw, -settings.ev_limit, settings.ev_limit)) * settings.strength)
    return corrections


def corrected_brightness(analysis, corrections):
    """Estimate unclipped global brightness; pixel clipping is not modeled."""
    if len(analysis.frames) != len(corrections):
        raise ValueError("Correction count does not match frames")
    values = []
    for frame, ev in zip(analysis.frames, corrections):
        if frame.error or frame.brightness is None or ev is None:
            values.append(None)
        else:
            _validate_ev(ev)
            values.append(frame.brightness * 2.0 ** ev)
    return values


def _validate_ev(ev):
    if type(ev) not in (int, float) or not math.isfinite(ev) or not -32 <= ev <= 32:
        raise ValueError("Exposure correction must be finite and within [-32, 32] EV")


def _validate_pixels(pixels):
    if not isinstance(pixels, np.ndarray) or pixels.dtype.kind != "u" or pixels.dtype.itemsize not in (1, 2):
        raise ValueError("Exposure correction requires unsigned 8/16-bit pixels")
    if pixels.ndim not in (2, 3) or not all(pixels.shape) or (pixels.ndim == 3 and pixels.shape[2] != 3):
        raise ValueError("Exposure correction requires opaque grayscale or RGB pixels")


def apply_exposure(pixels, ev):
    """Decode sRGB, multiply linear RGB uniformly, encode, clip and quantize.

    Row strips bound floating-point intermediates to about 1 million samples.
    Output allocation and one decoded frame remain full resolution. A zero EV
    correction returns an exact independent copy of the source integer pixels.
    """
    _validate_pixels(pixels)
    _validate_ev(ev)
    if ev == 0:
        return pixels.copy()
    maximum = np.iinfo(pixels.dtype).max
    output = np.empty_like(pixels)
    samples_per_row = int(np.prod(pixels.shape[1:]))
    rows = max(1, 1_048_576 // samples_per_row)
    gain = 2.0 ** ev
    for start in range(0, pixels.shape[0], rows):
        block = pixels[start:start + rows].astype(np.float64) / maximum
        linear = np.where(block <= 0.04045, block / 12.92,
                          ((block + 0.055) / 1.055) ** 2.4)
        linear *= gain
        # Clip in linear light before encoding to prevent fractional-power issues.
        np.clip(linear, 0, 1, out=linear)
        encoded = np.where(linear <= 0.0031308, linear * 12.92,
                           1.055 * linear ** (1 / 2.4) - 0.055)
        output[start:start + rows] = np.rint(np.clip(encoded, 0, 1) * maximum).astype(pixels.dtype)
    return output


@dataclass
class DecodedImage:
    pixels: np.ndarray
    exif: bytes | None = None
    icc_profile: bytes | None = None


def _orient(pixels, orientation):
    if orientation == 2:
        return np.fliplr(pixels)
    if orientation == 3:
        return np.rot90(pixels, 2)
    if orientation == 4:
        return np.flipud(pixels)
    if orientation == 5:
        return np.swapaxes(pixels, 0, 1)
    if orientation == 6:
        return np.rot90(pixels, 3)
    if orientation == 7:
        return np.flip(np.swapaxes(pixels, 0, 1), axis=(0, 1))
    if orientation == 8:
        return np.rot90(pixels, 1)
    if orientation != 1:
        raise ValueError("Invalid EXIF orientation")
    return pixels


def _check_color_metadata(icc_profile=None, exif=None, info=None):
    if icc_profile:
        raise ValueError("Embedded ICC profiles are not supported for correction. "
                         "Convert to sRGB and remove embedded ICC profile before correction")
    if exif is not None:
        colorspace = exif.get(40961)
        if 34665 in exif:
            colorspace = exif.get_ifd(34665).get(40961, colorspace)
        if colorspace is not None and colorspace != 1:
            raise ValueError("EXIF declares a non-sRGB or uncalibrated color space; convert to sRGB before correction")
    if info and "gamma" in info:
        if not math.isclose(info["gamma"], 0.45455, abs_tol=0.001):
            raise ValueError("PNG declares a non-sRGB transfer function; convert to sRGB before correction")
    if info and "chromaticity" in info:
        _check_chromaticity(info["chromaticity"], (0.3127, 0.329, 0.64, 0.33, 0.30, 0.60, 0.15, 0.06))


def _check_chromaticity(values, expected):
    try:
        values = np.asarray(values, dtype=float)
        valid = values.shape == (len(expected),) and np.allclose(values, expected, atol=0.0001, rtol=0)
    except (TypeError, ValueError):
        valid = False
    if not valid:
        raise ValueError("Image declares non-sRGB or unsupported chromaticity; convert to sRGB before correction")


def _check_tiff_chromaticity(tag, expected):
    values = np.asarray(tag.value, dtype=float)
    if values.shape == (len(expected) * 2,):
        denominators = values[1::2]
        if np.any(denominators == 0):
            raise ValueError("Invalid TIFF chromaticity rational value")
        values = values[::2] / denominators
    _check_chromaticity(values, expected)


def load_source(path, raw_settings=None, cancel=None):
    """Read a full source frame, preserving unsigned precision and orientation.

    Untagged RGB/grayscale is assumed sRGB. All embedded ICC profiles and known
    non-sRGB declarations are rejected conservatively, including at zero EV.
    JPEG/PNG EXIF is retained with orientation normalized to 1. TIFF structural
    IFD/EXIF data is not copied because it may contain invalid source offsets.
    """
    path = Path(path)
    if is_raw(path):
        return DecodedImage(decode_raw(path, raw_settings, cancel))
    if path.suffix.lower() in {".tif", ".tiff"}:
        with tifffile.TiffFile(path) as tif:
            page = tif.pages[0]
            icc = page.tags.get(34675)
            _check_color_metadata(icc.value if icc else None)
            exif_tag = page.tags.get(34665)
            colorspace = page.tags.get(40961)
            colorspace = colorspace.value if colorspace else None
            if exif_tag:
                exif_data = exif_tag.value
                if not isinstance(exif_data, dict):
                    raise ValueError("Unsupported TIFF EXIF color metadata")
                colorspace = exif_data.get("ColorSpace", colorspace)
            if colorspace is not None and colorspace != 1:
                raise ValueError("TIFF EXIF declares a non-sRGB or uncalibrated color space; convert to sRGB before correction")
            for tag_id, expected in ((318, (0.3127, 0.329)),
                                     (319, (0.64, 0.33, 0.30, 0.60, 0.15, 0.06))):
                tag = page.tags.get(tag_id)
                if tag:
                    _check_tiff_chromaticity(tag, expected)
            if page.photometric not in {0, 1, 2} or page.extrasamples:
                raise ValueError("Correction requires opaque grayscale or RGB TIFF")
            if page.tags.get(301):
                raise ValueError("TIFF TransferFunction is unsupported; convert to sRGB before correction")
            pixels = page.asarray()
            if page.planarconfig == 2 and pixels.ndim == 3:
                pixels = np.moveaxis(pixels, 0, -1)
            _validate_pixels(pixels)
            if page.photometric == 0:
                pixels = np.iinfo(pixels.dtype).max - pixels
            orientation = page.tags.get(274)
            pixels = _orient(pixels, int(orientation.value) if orientation else 1)
            return DecodedImage(np.ascontiguousarray(pixels))
    with Image.open(path) as image:
        exif = image.getexif()
        _check_color_metadata(image.info.get("icc_profile"), exif, image.info)
        if image.mode not in {"RGB", "L", "1", "P"} or "transparency" in image.info:
            raise ValueError("Correction requires opaque 8-bit RGB/grayscale JPEG or PNG")
        if image.mode in {"1", "P"}:
            image = image.convert("RGB")
        pixels = _orient(np.asarray(image), exif.get(274, 1))
        _validate_pixels(pixels)
        exif[274] = 1
        # These optional dimensions describe the normalized raster, not the source.
        for tag in (256, 40962):
            if tag in exif:
                exif[tag] = pixels.shape[1]
        for tag in (257, 40963):
            if tag in exif:
                exif[tag] = pixels.shape[0]
        if 34665 in exif:
            nested = exif.get_ifd(34665)
            if 40962 in nested:
                nested[40962] = pixels.shape[1]
            if 40963 in nested:
                nested[40963] = pixels.shape[0]
        return DecodedImage(np.array(pixels, copy=True, order="C"), exif.tobytes())


def load_corrected_preview(path, ev, size=(1600, 1000), raw_settings=None):
    """Correct at source precision before converting to an 8-bit RGB preview."""
    decoded = load_source(path, raw_settings=raw_settings) if is_raw(path) else load_source(path)
    pixels = apply_exposure(decoded.pixels, ev)
    if pixels.dtype.itemsize == 2:
        display = np.empty(pixels.shape, dtype=np.uint8)
        rows = max(1, 1_048_576 // int(np.prod(pixels.shape[1:])))
        for start in range(0, pixels.shape[0], rows):
            display[start:start + rows] = ((pixels[start:start + rows].astype(np.uint32) + 128) // 257).astype(np.uint8)
        pixels = display
    image = Image.fromarray(pixels).convert("RGB")
    image.thumbnail(size)
    return image
