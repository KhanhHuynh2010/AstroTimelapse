"""Bounded display images; source pixels are never written."""
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
import tifffile


def load_preview(path: Path, size=(1600, 1000)) -> Image.Image:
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


def dimensions(path: Path) -> tuple[int, int]:
    with Image.open(path) as image:
        width, height = image.size
        return (height, width) if image.getexif().get(274) in {5, 6, 7, 8} else (width, height)
