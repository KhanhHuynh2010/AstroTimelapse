"""sRGB colour-metadata checks shared by analysis and correction (no Qt).

AstroLapse processes pixels with the sRGB transfer function. Untagged images
are assumed sRGB. An embedded ICC profile is accepted only when converting a
grid of colours through it to the built-in sRGB profile changes them by at most
a rounding step: this accepts the sRGB profiles written by Lightroom, Photoshop
and Windows, and rejects Adobe RGB, Display P3, ProPhoto, linear, grayscale and
monitor profiles. Pixels are never colour-converted.
"""
from functools import lru_cache
import io
import math

import numpy as np
from PIL import Image, ImageCms

SRGB_WHITE = (0.3127, 0.329)
SRGB_PRIMARIES = (0.64, 0.33, 0.30, 0.60, 0.15, 0.06)
# Measured on 8-bit code values: sRGB variants differ by <= 1 (mean 0.003),
# wide-gamut or linear profiles by tens of code values.
MAX_CODE_ERROR = 2
MEAN_CODE_ERROR = 0.1
_CONVERT = "Convert to sRGB before correction."


def _grid():
    values = np.linspace(0, 255, 16).round().astype(np.uint8)
    return np.stack(np.meshgrid(values, values, values, indexing="ij"), -1).reshape(64, 64, 3)


_GRID = _grid()
_SRGB = ImageCms.createProfile("sRGB")


def profile_description(icc):
    try:
        return ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(icc))).strip() or "unnamed"
    except Exception:
        return "unreadable"


@lru_cache(maxsize=64)
def srgb_profile_problem(icc: bytes):
    """None when the RGB profile is equivalent to sRGB; otherwise a short reason."""
    try:
        profile = ImageCms.ImageCmsProfile(io.BytesIO(icc))
    except Exception:
        return "it cannot be read"
    if profile.profile.xcolor_space.strip() != "RGB":
        return f"it describes {profile.profile.xcolor_space.strip() or 'an unknown'} colour, not RGB"
    try:
        transform = ImageCms.buildTransform(profile, _SRGB, "RGB", "RGB",
                                            renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC)
        converted = np.asarray(ImageCms.applyTransform(Image.fromarray(_GRID), transform)).astype(int)
    except Exception:
        return "it cannot be compared with sRGB"
    error = np.abs(converted - _GRID)
    if error.max() > MAX_CODE_ERROR or error.mean() > MEAN_CODE_ERROR:
        return f"it differs from sRGB by up to {int(error.max())}/255"
    return None


def check_icc(icc, channels=3):
    """Raise ValueError unless the embedded profile (if any) is sRGB for RGB pixels."""
    if not icc:
        return
    icc = bytes(icc)
    if channels != 3:
        raise ValueError(f"Embedded ICC profile '{profile_description(icc)}' on a grayscale image is "
                         f"not supported. {_CONVERT}")
    problem = srgb_profile_problem(icc)
    if problem:
        raise ValueError(f"Embedded ICC profile '{profile_description(icc)}' is not sRGB: {problem}. "
                         f"{_CONVERT}")


def _check_chromaticity(values, expected):
    try:
        values = np.asarray(values, dtype=float)
        valid = values.shape == (len(expected),) and np.allclose(values, expected, atol=0.0001, rtol=0)
    except (TypeError, ValueError):
        valid = False
    if not valid:
        raise ValueError(f"Image declares non-sRGB or unsupported chromaticity. {_CONVERT}")


def _check_exif_colorspace(colorspace):
    if colorspace is not None and colorspace != 1:
        raise ValueError(f"EXIF declares a non-sRGB or uncalibrated color space. {_CONVERT}")


def check_pillow_image(image):
    """JPEG/PNG: ICC profile, EXIF ColorSpace and PNG gAMA/cHRM declarations."""
    channels = 1 if image.mode in {"L", "1"} else 3
    check_icc(image.info.get("icc_profile"), channels)
    exif = image.getexif()
    colorspace = exif.get(40961)
    if 34665 in exif:
        colorspace = exif.get_ifd(34665).get(40961, colorspace)
    _check_exif_colorspace(colorspace)
    info = image.info
    if "gamma" in info and not math.isclose(info["gamma"], 0.45455, abs_tol=0.001):
        raise ValueError(f"PNG declares a non-sRGB transfer function. {_CONVERT}")
    if "chromaticity" in info:
        _check_chromaticity(info["chromaticity"], SRGB_WHITE + SRGB_PRIMARIES)


def _check_tiff_chromaticity(tag, expected):
    values = np.asarray(tag.value, dtype=float)
    if values.shape == (len(expected) * 2,):
        denominators = values[1::2]
        if np.any(denominators == 0):
            raise ValueError("Invalid TIFF chromaticity rational value")
        values = values[::2] / denominators
    _check_chromaticity(values, expected)


def check_tiff_page(page):
    """TIFF: ICC tag, EXIF ColorSpace, white point/primaries and TransferFunction."""
    icc = page.tags.get(34675)
    channels = 3 if page.photometric == 2 else 1
    check_icc(icc.value if icc else None, channels)
    colorspace = page.tags.get(40961)
    colorspace = colorspace.value if colorspace else None
    exif_tag = page.tags.get(34665)
    if exif_tag:
        if not isinstance(exif_tag.value, dict):
            raise ValueError("Unsupported TIFF EXIF color metadata")
        colorspace = exif_tag.value.get("ColorSpace", colorspace)
    _check_exif_colorspace(colorspace)
    for tag_id, expected in ((318, SRGB_WHITE), (319, SRGB_PRIMARIES)):
        tag = page.tags.get(tag_id)
        if tag:
            _check_tiff_chromaticity(tag, expected)
    if page.tags.get(301):
        raise ValueError(f"TIFF TransferFunction is unsupported. {_CONVERT}")
