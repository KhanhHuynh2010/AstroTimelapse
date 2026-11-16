"""Linear-light exposure correction with bounded intermediate arrays (no Qt)."""
from dataclasses import asdict, dataclass
import math
from pathlib import Path

import numpy as np
from PIL import Image
import tifffile

from .color_profile import check_pillow_image, check_tiff_page
from .luminance_analyzer import BLACK_FLOOR, EPSILON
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

    Failed frames retain None. Black frames at the analysis black floor have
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
        if not settings.enabled or settings.strength == 0 or original <= BLACK_FLOOR:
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

    The mapping depends only on each sample's code value, so it is evaluated
    once per possible value (256 or 65536) by the reference formula and applied
    as a lookup table: bit-identical to per-pixel evaluation, roughly 10x faster
    on camera frames. A zero EV correction returns an exact independent copy.
    """
    _validate_pixels(pixels)
    _validate_ev(ev)
    if ev == 0:
        return pixels.copy()
    lut = _exposure_reference(np.arange(np.iinfo(pixels.dtype).max + 1, dtype=pixels.dtype)
                              .reshape(1, -1), ev)[0]
    if pixels.dtype == np.uint8:
        # Pillow's C lookup gives the same bytes as lut[pixels] about 4x faster
        # on camera frames and releases the GIL for parallel frame preparation.
        image = Image.fromarray(np.ascontiguousarray(pixels))
        return np.array(image.point(lut.tolist() * len(image.getbands())))
    return lut[pixels]


def _exposure_reference(pixels, ev):
    """Per-pixel reference formula; row strips bound float intermediates (~1M samples)."""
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


def exposure_lut_8bit(ev):
    """256-entry table equal to apply_exposure on every 8-bit code value.

    Used for real-time playback of 8-bit cached previews; export and video
    still correct the full-precision source.
    """
    _validate_ev(ev)
    return _exposure_reference(np.arange(256, dtype=np.uint8).reshape(1, 256), ev)[0]


def exposure_lut_8_to_16(ev):
    """256-entry table mapping 8-bit sRGB codes to corrected 16-bit sRGB codes.

    The reference formula with a 16-bit result, for 10-bit video from 8-bit
    sources: the correction itself then adds no 8-bit rounding. Zero EV is
    the exact 8-to-16-bit expansion (code * 257).
    """
    _validate_ev(ev)
    values = np.arange(256, dtype=np.float64) / 255
    linear = np.where(values <= 0.04045, values / 12.92, ((values + 0.055) / 1.055) ** 2.4)
    linear = np.clip(linear * 2.0 ** ev, 0, 1)
    encoded = np.where(linear <= 0.0031308, linear * 12.92, 1.055 * linear ** (1 / 2.4) - 0.055)
    return np.rint(np.clip(encoded, 0, 1) * 65535).astype(np.uint16)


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


def load_source(path, raw_settings=None, cancel=None):
    """Read a full source frame, preserving unsigned precision and orientation.

    Untagged RGB/grayscale is assumed sRGB. Embedded ICC profiles are accepted
    only when measurably equivalent to sRGB and are carried to exports; other
    profiles and known non-sRGB declarations are rejected, including at zero EV.
    JPEG/PNG EXIF is retained with orientation normalized to 1. TIFF structural
    IFD/EXIF data is not copied because it may contain invalid source offsets.
    """
    path = Path(path)
    if is_raw(path):
        return DecodedImage(decode_raw(path, raw_settings, cancel))
    if path.suffix.lower() in {".tif", ".tiff"}:
        with tifffile.TiffFile(path) as tif:
            page = tif.pages[0]
            if page.photometric not in {0, 1, 2} or page.extrasamples:
                raise ValueError("Correction requires opaque grayscale or RGB TIFF")
            check_tiff_page(page)
            icc = page.tags.get(34675)
            icc = bytes(icc.value) if icc else None
            pixels = page.asarray()
            if page.planarconfig == 2 and pixels.ndim == 3:
                pixels = np.moveaxis(pixels, 0, -1)
            _validate_pixels(pixels)
            if page.photometric == 0:
                pixels = np.iinfo(pixels.dtype).max - pixels
            orientation = page.tags.get(274)
            pixels = _orient(pixels, int(orientation.value) if orientation else 1)
            return DecodedImage(np.ascontiguousarray(pixels), icc_profile=icc)
    with Image.open(path) as image:
        exif = image.getexif()
        check_pillow_image(image)
        icc = image.info.get("icc_profile") or None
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
        return DecodedImage(np.array(pixels, copy=True, order="C"), exif.tobytes(), icc)


_TRANSPOSE = {2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180,
              4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE,
              6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE,
              8: Image.Transpose.ROTATE_90}


def is_pillow_source(path):
    """True for 8-bit JPEG/PNG sources, which load_corrected_rgb can handle."""
    return not is_raw(path) and Path(path).suffix.lower() not in {".tif", ".tiff"}


def load_corrected_rgb(path, ev, draft_size=None):
    """Corrected, oriented RGB image of an 8-bit JPEG/PNG source.

    Same checks and the same bytes as load_source + apply_exposure converted
    to RGB, but decode, lookup and orientation stay inside Pillow, which
    releases the GIL: parallel frame preparation scales instead of queueing
    on NumPy copies.

    draft_size is for previews only: a JPEG may then be decoded at a reduced
    scale no smaller than that size on either axis, which is much faster but
    no longer the full-resolution raster. Export and video never pass it.
    """
    _validate_ev(ev)
    with Image.open(path) as image:
        orientation = image.getexif().get(274, 1)
        check_pillow_image(image)
        if draft_size is not None:
            image.draft("RGB", draft_size)
        if image.mode not in {"RGB", "L", "1", "P"} or "transparency" in image.info:
            raise ValueError("Correction requires opaque 8-bit RGB/grayscale JPEG or PNG")
        if orientation != 1 and orientation not in _TRANSPOSE:
            raise ValueError("Invalid EXIF orientation")
        rgb = image.convert("RGB")
    if not rgb.width or not rgb.height:
        raise ValueError("Exposure correction requires opaque grayscale or RGB pixels")
    if ev != 0:
        rgb = rgb.point(exposure_lut_8bit(ev).tolist() * 3)
    return rgb.transpose(_TRANSPOSE[orientation]) if orientation != 1 else rgb


def load_corrected_preview(path, ev, size=(1600, 1000), raw_settings=None):
    """Correct at source precision before converting to an 8-bit RGB preview.

    size None returns the whole frame at source resolution (zoomed viewing).
    """
    if is_pillow_source(path):
        if size is None:
            return load_corrected_rgb(path, ev)
        # The longer side covers either orientation of the preview box.
        image = load_corrected_rgb(path, ev, draft_size=(max(size), max(size)))
        image.thumbnail(size)
        return image
    decoded = load_source(path, raw_settings=raw_settings) if is_raw(path) else load_source(path)
    pixels = apply_exposure(decoded.pixels, ev)
    if pixels.dtype.itemsize == 2:
        display = np.empty(pixels.shape, dtype=np.uint8)
        rows = max(1, 1_048_576 // int(np.prod(pixels.shape[1:])))
        for start in range(0, pixels.shape[0], rows):
            display[start:start + rows] = ((pixels[start:start + rows].astype(np.uint32) + 128) // 257).astype(np.uint8)
        pixels = display
    image = Image.fromarray(pixels).convert("RGB")
    if size is not None:
        image.thumbnail(size)
    return image
