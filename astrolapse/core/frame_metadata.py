"""Per-frame capture metadata (ISO, shutter, aperture, time), independent of Qt.

Metadata is informational and feeds later exposure-ramp compensation. Reading
never raises: a missing or unreadable field is reported as None. Values are
taken from the file's primary EXIF directory; manual lenses commonly report
no aperture (FNumber 0), which is returned as None.
"""
from dataclasses import dataclass
from datetime import datetime
import logging
import math
from pathlib import Path

from PIL import Image
import tifffile

from .raw_decoder import is_raw

_TIFF_STRUCTURED = {".tif", ".tiff"}
_EXIF_TIME_FORMAT = "%Y:%m:%d %H:%M:%S"


@dataclass(frozen=True)
class FrameMetadata:
    iso: float | None = None
    exposure_time: float | None = None
    f_number: float | None = None
    captured: datetime | None = None
    camera: str | None = None


def _positive(value):
    """Convert EXIF integers, rationals and (num, den) pairs to a positive float."""
    try:
        if isinstance(value, (tuple, list)):
            if len(value) == 2 and all(isinstance(v, int) for v in value):
                if value[1] == 0:
                    return None
                value = value[0] / value[1]
            elif value:
                value = value[0]
            else:
                return None
        number = float(value)
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def _captured(text, subsec=None):
    if isinstance(text, bytes):
        text = text.decode("ascii", "replace")
    if not isinstance(text, str):
        return None
    try:
        value = datetime.strptime(text.strip("\0 ")[:19], _EXIF_TIME_FORMAT)
    except ValueError:
        return None
    if isinstance(subsec, bytes):
        subsec = subsec.decode("ascii", "replace")
    digits = "".join(c for c in str(subsec or "") if c.isdigit())[:6]
    return value.replace(microsecond=int(digits.ljust(6, "0"))) if digits else value


def _text(value):
    if isinstance(value, bytes):
        value = value.decode("ascii", "replace")
    if isinstance(value, str):
        value = value.strip("\0 ")
        return value or None
    return None


def _from_tiff(path):
    with tifffile.TiffFile(path) as tif:
        tags = tif.pages[0].tags
        exif_tag = tags.get(34665)
        exif = exif_tag.value if exif_tag and isinstance(exif_tag.value, dict) else {}
        model = tags.get(272)
        iso = exif.get("ISOSpeedRatings", exif.get("PhotographicSensitivity"))
        return FrameMetadata(
            iso=_positive(iso), exposure_time=_positive(exif.get("ExposureTime")),
            f_number=_positive(exif.get("FNumber")),
            captured=_captured(exif.get("DateTimeOriginal"), exif.get("SubSecTimeOriginal")),
            camera=_text(model.value) if model else None)


def _from_pillow(path):
    with Image.open(path) as image:
        exif = image.getexif()
        nested = exif.get_ifd(34665)
        return FrameMetadata(
            iso=_positive(nested.get(34855)), exposure_time=_positive(nested.get(33434)),
            f_number=_positive(nested.get(33437)),
            captured=_captured(nested.get(36867), nested.get(37521)),
            camera=_text(exif.get(272)))


def read_metadata(path) -> FrameMetadata:
    path = Path(path)
    try:
        if is_raw(path) or path.suffix.lower() in _TIFF_STRUCTURED:
            return _from_tiff(path)
        return _from_pillow(path)
    except Exception:
        # Non-TIFF RAW containers (e.g. CR3) and damaged files have no readable EXIF here.
        logging.getLogger(__name__).debug("No readable metadata in %s", path, exc_info=True)
        return FrameMetadata()


def capture_intervals(metadata):
    """Seconds since the previous frame's capture time; None where unknown."""
    intervals = [None] * len(metadata)
    for index in range(1, len(metadata)):
        previous, current = metadata[index - 1].captured, metadata[index].captured
        if previous is not None and current is not None:
            intervals[index] = (current - previous).total_seconds()
    return intervals


def format_shutter(seconds):
    if seconds is None:
        return "n/a"
    if seconds >= 0.3:
        return f"{seconds:g}s"
    return f"1/{round(1 / seconds)}"
