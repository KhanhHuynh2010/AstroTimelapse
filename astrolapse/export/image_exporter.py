"""Transactional, source-preserving corrected image-sequence export (no Qt)."""
from dataclasses import asdict, dataclass
import json
import logging
import os
from pathlib import Path
import shutil
import tempfile
from threading import Event

import numpy as np
from PIL import Image
import tifffile

from astrolapse import __version__
from astrolapse.core.deflicker_engine import (
    DeflickerSettings, apply_exposure, calculate_corrections, load_source,
)
from astrolapse.core.luminance_analyzer import Analysis, source_signature
from astrolapse.core.sequence_manager import Cancelled
from astrolapse.core.raw_decoder import RawSettings, is_raw

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExportSettings:
    format: str = "tiff"
    bit_depth: int = 16
    jpeg_quality: int = 95

    def __post_init__(self):
        if self.format not in {"tiff", "jpeg"}:
            raise ValueError("Export format must be tiff or jpeg")
        if type(self.bit_depth) is not int or self.bit_depth not in {8, 16}:
            raise ValueError("Export bit depth must be 8 or 16")
        if self.format == "jpeg" and self.bit_depth != 8:
            raise ValueError("JPEG export requires 8-bit output")
        if type(self.jpeg_quality) is not int or not 1 <= self.jpeg_quality <= 100:
            raise ValueError("JPEG quality must be an integer from 1 to 100")

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise ValueError("Invalid image export settings")
        try:
            return cls(**data)
        except TypeError as error:
            raise ValueError("Invalid image export settings") from error


@dataclass(frozen=True)
class ExportResult:
    paths: list[str]
    manifest: str

    @property
    def count(self):
        return len(self.paths)


def _check_cancel(cancel):
    if cancel.is_set():
        raise Cancelled()


def _output_path(output_folder, sources):
    requested = Path(output_folder).absolute()
    if os.path.lexists(requested):
        raise FileExistsError("Output folder already exists; choose a new folder")
    parent = requested.parent.resolve(strict=True)
    if not parent.is_dir():
        raise ValueError("Output parent must be an existing directory")
    destination = parent / requested.name
    if any(source == destination or destination in source.parents for source in sources):
        raise ValueError("Output folder cannot contain or overwrite source images")
    return destination


def _cleanup_staging(staging, parent):
    """Remove only the private sibling directory created for this export."""
    resolved = staging.resolve()
    if (staging.is_symlink() or resolved.parent != parent or
            not resolved.name.startswith(".astrolapse-export-")):
        raise RuntimeError("Refusing to clean an unexpected staging path")
    shutil.rmtree(resolved)


def _convert_bit_depth(pixels, bit_depth):
    dtype = np.dtype("uint8" if bit_depth == 8 else "uint16")
    if pixels.dtype.kind != "u" or pixels.dtype.itemsize not in (1, 2):
        raise ValueError("Export requires unsigned 8/16-bit source pixels")
    if pixels.dtype.itemsize == dtype.itemsize:
        return pixels.astype(dtype, copy=False)
    if pixels.dtype.itemsize == 1 and bit_depth == 16:
        output = pixels.astype(np.uint16)
        output *= 257
        return output
    if pixels.dtype.itemsize == 2 and bit_depth == 8:
        # Bound integer intermediates for full-resolution camera frames and round
        # to nearest instead of truncating dark signals. Handles either byte order.
        output = np.empty(pixels.shape, dtype=np.uint8)
        rows = max(1, 1_048_576 // int(np.prod(pixels.shape[1:])))
        for start in range(0, len(pixels), rows):
            block = pixels[start:start + rows].astype(np.uint32)
            output[start:start + rows] = ((block + 128) // 257).astype(np.uint8)
        return output
    raise ValueError("Export requires unsigned 8/16-bit source pixels")


def _write_image(path, pixels, decoded, settings):
    pixels = _convert_bit_depth(pixels, settings.bit_depth)
    if settings.format == "jpeg":
        options = {"quality": settings.jpeg_quality, "subsampling": 0}
        if decoded.exif:
            options["exif"] = decoded.exif
        if decoded.icc_profile:
            options["icc_profile"] = decoded.icc_profile
        with Image.fromarray(pixels) as image:
            image.save(path, format="JPEG", **options)
    else:
        tags = []
        if decoded.icc_profile:
            tags.append((34675, "B", len(decoded.icc_profile), decoded.icc_profile, False))
        # Full EXIF IFDs contain offsets into the original file. Copy only safe
        # textual values; pixel orientation has already been normalized by core.
        if decoded.exif:
            exif = Image.Exif()
            exif.load(decoded.exif)
            for tag in (270, 271, 272, 306, 315, 33432):
                value = exif.get(tag)
                if isinstance(value, str) and value.isascii():
                    tags.append((tag, "s", 0, value, False))
        tifffile.imwrite(path, pixels, photometric="rgb" if pixels.ndim == 3 else "minisblack",
                         metadata=None, software=f"AstroLapse {__version__}", extratags=tags)


def export_sequence(paths, analysis, deflicker_settings, output_folder, export_settings,
                    cancel: Event, progress=lambda *args: None, raw_settings=None):
    """Export every frame or publish nothing, into a previously nonexistent folder.

    On Windows, the final directory rename also refuses a destination created by
    another process. Source size/mtime signatures are checked throughout; they
    cannot detect external edits preserving both attributes. Export is sequential
    and retains at most one decoded/corrected source frame at a time.
    """
    _check_cancel(cancel)
    sources = [Path(path).resolve() for path in paths]
    if not sources:
        raise ValueError("No source frames to export")
    destination = _output_path(output_folder, sources)
    settings = ExportSettings.from_dict(export_settings.to_dict())
    correction_settings = DeflickerSettings.from_dict(deflicker_settings.to_dict())
    raw_settings = raw_settings or RawSettings()
    if analysis is None:
        raise ValueError("Analyze the sequence before exporting")
    validated = Analysis.from_dict(analysis.to_dict(), len(sources))
    if not validated.matches_sources(sources, raw_settings):
        raise ValueError("Source files changed; analyze the sequence again before exporting")
    corrections = calculate_corrections(validated, correction_settings)
    failed = [index + 1 for index, frame in enumerate(validated.frames)
              if frame.error or corrections[index] is None or validated.signatures[index] is None]
    if failed:
        raise ValueError(f"Cannot export failed or missing frames: {', '.join(map(str, failed))}")
    _check_cancel(cancel)
    staging = Path(tempfile.mkdtemp(prefix=".astrolapse-export-", dir=destination.parent)).resolve()
    published = False
    names, records = [], []
    try:
        extension = ".tif" if settings.format == "tiff" else ".jpg"
        for index, (source, ev) in enumerate(zip(sources, corrections)):
            _check_cancel(cancel)
            signature = validated.signatures[index]
            if source_signature(source) != signature:
                raise ValueError(f"Source changed before export: {source.name}; analyze again")
            decoded = (load_source(source, raw_settings=raw_settings, cancel=cancel) if is_raw(source)
                       else load_source(source))
            _check_cancel(cancel)
            corrected = apply_exposure(decoded.pixels, ev)
            name = f"frame{index + 1:06d}{extension}"
            _write_image(staging / name, corrected, decoded, settings)
            del corrected, decoded
            if source_signature(source) != signature:
                raise ValueError(f"Source changed during export: {source.name}; analyze again")
            _check_cancel(cancel)
            names.append(name)
            records.append({"frame": index + 1, "source": str(source), "output": name,
                            "ev_correction": ev, "source_signature": signature})
            progress(index + 1, len(sources), name)
        manifest_name = "manifest.json"
        manifest = {"schema_version": 1, "application_version": __version__,
                    "deflicker": correction_settings.to_dict(), "export": settings.to_dict(),
                    "color_assumption": "Untagged sources are assumed sRGB; embedded profiles must be sRGB and are retained",
                    "metadata_policy": "JPEG retains normalized EXIF; TIFF retains safe text tags only",
                    "frames": records}
        if any(is_raw(source) for source in sources):
            manifest["raw_settings"] = raw_settings.to_dict()
            manifest["raw_settings_key"] = validated.raw_settings_key
        (staging / manifest_name).write_text(json.dumps(manifest, indent=2, ensure_ascii=False,
                                                       allow_nan=False), encoding="utf-8")
        _check_cancel(cancel)
        if not validated.matches_sources(sources, raw_settings):
            raise ValueError("Source files changed during export; analyze the sequence again")
        _check_cancel(cancel)
        if os.path.lexists(destination):
            raise FileExistsError("Output folder appeared during export; nothing was overwritten")
        _check_cancel(cancel)
        # Windows rename refuses any existing destination, including empty folders.
        staging.rename(destination)
        published = True
        return ExportResult([str(destination / name) for name in names], str(destination / manifest_name))
    finally:
        if not published:
            try:
                _cleanup_staging(staging, destination.parent)
            except OSError:
                log.exception("Could not remove export staging directory: %s", staging)
