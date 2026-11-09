"""Bounded display images; source pixels are never written."""
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
import tifffile

from .raw_decoder import decode_raw, extract_embedded_preview, is_raw, raw_dimensions


def _to_uint8(pixels):
    """Round 16-bit samples to 8-bit in row strips that bound integer intermediates."""
    if pixels.dtype == np.uint8:
        return pixels
    display = np.empty(pixels.shape, dtype=np.uint8)
    rows = max(1, 1_048_576 // max(1, int(np.prod(pixels.shape[1:]))))
    for start in range(0, len(pixels), rows):
        display[start:start + rows] = ((pixels[start:start + rows].astype(np.uint32) + 128) // 257).astype(np.uint8)
    return display


def load_preview(path: Path, size=(1600, 1000), raw_settings=None, cancel=None) -> Image.Image:
    """Return a display image. RAW uses the camera's embedded JPEG when present.

    ``info["embedded_preview"]`` marks camera renderings; ``info["source_size"]``
    gives the developed RAW size (None when it cannot be read cheaply).
    """
    if is_raw(path):
        image = extract_embedded_preview(path)
        if image is not None:
            image.thumbnail(size)
            image.info["source_size"] = raw_dimensions(path)
            image.info["embedded_preview"] = True
            return image
        data = decode_raw(path, raw_settings, cancel)
        image = Image.fromarray(_to_uint8(data))
        source_size = image.size
        image.thumbnail(size)
        image = image.convert("RGB")
        image.info["source_size"] = source_size
        image.info["embedded_preview"] = False
        return image
    if path.suffix.lower() in {".tif", ".tiff"}:
        with tifffile.TiffFile(path) as tif:
            page = tif.pages[0]
            data = page.asarray()
            if page.planarconfig == 2 and data.ndim == 3:
                data = np.moveaxis(data, 0, -1)
            if data.dtype not in (np.dtype("uint8"), np.dtype("uint16")):
                raise ValueError("Only 8-bit and 16-bit unsigned TIFF previews are supported")
            if page.photometric == 0:
                # MinIsWhite: match analysis and correction, which invert it.
                data = np.iinfo(data.dtype).max - data
            image = Image.fromarray(_to_uint8(data))
            orientation = page.tags.get("Orientation")
            if orientation:
                image.getexif()[274] = orientation.value
            image = ImageOps.exif_transpose(image)
            image.thumbnail(size)
            return image.convert("RGB")
    with Image.open(path) as source:
        source.draft("RGB", size)
        image = ImageOps.exif_transpose(source)
        image.thumbnail(size)
        return image.convert("RGB")


def dimensions(path: Path, raw_settings=None, cancel=None) -> tuple[int, int]:
    if is_raw(path):
        size = raw_dimensions(path)
        if size is not None:
            return size
        data = decode_raw(path, raw_settings, cancel)
        return data.shape[1], data.shape[0]
    with Image.open(path) as image:
        width, height = image.size
        return (height, width) if image.getexif().get(274) in {5, 6, 7, 8} else (width, height)
