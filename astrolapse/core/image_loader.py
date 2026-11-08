"""Bounded display images; source pixels are never written."""
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
import tifffile

from .raw_decoder import decode_raw, is_raw


def load_preview(path: Path, size=(1600, 1000), raw_settings=None, cancel=None) -> Image.Image:
    if is_raw(path):
        data = decode_raw(path, raw_settings, cancel)
        display = np.empty(data.shape, dtype=np.uint8)
        rows = max(1, 1_048_576 // int(np.prod(data.shape[1:])))
        for start in range(0, len(data), rows):
            display[start:start + rows] = ((data[start:start + rows].astype(np.uint32) + 128) // 257).astype(np.uint8)
        image = Image.fromarray(display)
        source_size = image.size
        image.thumbnail(size)
        image.info["source_size"] = source_size
        return image.convert("RGB")
    if path.suffix.lower() in {".tif", ".tiff"}:
        with tifffile.TiffFile(path) as tif:
            page = tif.pages[0]
            data = page.asarray()
            if page.planarconfig == 2 and data.ndim == 3:
                data = np.moveaxis(data, 0, -1)
            if data.dtype == np.uint16:
                data = (data / 257).astype(np.uint8)
            elif data.dtype != np.uint8:
                raise ValueError("Only 8-bit and 16-bit unsigned TIFF previews are supported")
            image = Image.fromarray(data)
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
        data = decode_raw(path, raw_settings, cancel)
        return data.shape[1], data.shape[0]
    with Image.open(path) as image:
        width, height = image.size
        return (height, width) if image.getexif().get(274) in {5, 6, 7, 8} else (width, height)
