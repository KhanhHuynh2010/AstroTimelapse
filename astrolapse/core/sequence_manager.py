"""Sequence scanning and disk-backed display cache, independent of Qt."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field
import hashlib
import logging
import os
from pathlib import Path
import re
import tempfile
from threading import Event
from typing import TYPE_CHECKING

from PIL import Image

from .frame_metadata import FrameMetadata, read_metadata
from .image_loader import dimensions, load_preview
from .raw_decoder import RAW_EXTENSIONS, RawSettings, is_raw, rawpy_unavailable_reason, resolve_white_balance

if TYPE_CHECKING:
    from .luminance_analyzer import Analysis
    from .deflicker_engine import DeflickerSettings
    from astrolapse.export.image_exporter import ExportSettings
    from astrolapse.export.video_encoder import VideoSettings

EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff"} | RAW_EXTENSIONS
# Frames imported concurrently. TIFF and RAW previews decode the full frame
# (16-bit TIFF, RAW fallback), so fewer of them are held in memory at once.
IMPORT_WORKERS = 8
TIFF_IMPORT_WORKERS = 4
RAW_IMPORT_WORKERS = 2


class Cancelled(Exception):
    pass


def _default_deflicker_settings():
    # Lazy imports keep the processing modules independent of import order.
    from .deflicker_engine import DeflickerSettings
    return DeflickerSettings()


def _default_export_settings():
    from astrolapse.export.image_exporter import ExportSettings
    return ExportSettings()


def _default_video_settings():
    from astrolapse.export.video_encoder import VideoSettings
    return VideoSettings()


@dataclass
class Sequence:
    folder: str
    frames: list[str] = field(default_factory=list)
    sizes: list[tuple[int, int]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # Read from the sources at every import; not persisted in project files.
    metadata: list[FrameMetadata] = field(default_factory=list)
    analysis: "Analysis | None" = None
    smoothing_window: int = 21
    deflicker_settings: "DeflickerSettings" = field(default_factory=_default_deflicker_settings)
    export_settings: "ExportSettings" = field(default_factory=_default_export_settings)
    video_settings: "VideoSettings" = field(default_factory=_default_video_settings)
    raw_settings: RawSettings = field(default_factory=RawSettings)


def natural_key(path):
    return tuple((1, int(part)) if part.isdigit() else (0, part.casefold())
                 for part in re.split(r"(\d+)", Path(path).name))


class PreviewCache:
    def __init__(self, root: Path, raw_settings=None):
        self.root = root
        self.raw_settings = raw_settings or RawSettings()
        self.source_sizes = {}
        root.mkdir(parents=True, exist_ok=True)

    def path(self, source: Path, thumbnail=False):
        stat = source.stat()
        key = f"v1:{source.resolve()}:{stat.st_size}:{stat.st_mtime_ns}:{thumbnail}"
        if is_raw(source):
            # Preview 2: camera-embedded JPEG with a RAW-decode fallback.
            key += ":raw:" + self.raw_settings.cache_key() + ":preview:2"
        return self.root / (hashlib.sha256(key.encode()).hexdigest() + ".jpg")

    def get(self, source: Path, thumbnail=False, cancel=None):
        destination = self.path(source, thumbnail)
        if not destination.exists():
            if thumbnail:
                with Image.open(self.get(source, cancel=cancel)) as preview:
                    image = preview.copy()
                    image.thumbnail((128, 80))
            else:
                image = (load_preview(source, raw_settings=self.raw_settings, cancel=cancel) if is_raw(source)
                         else load_preview(source))
                if is_raw(source):
                    self.source_sizes[str(destination)] = image.info["source_size"]
            if is_raw(source) and self.path(source, thumbnail) != destination:
                raise ValueError("RAW source or processing profile changed during preview; import again")
            with tempfile.NamedTemporaryFile(dir=self.root, suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
            try:
                image.save(temporary, format="JPEG", quality=88)
                if is_raw(source) and self.path(source, thumbnail) != destination:
                    raise ValueError("RAW source or processing profile changed during preview; import again")
                temporary.replace(destination)
            finally:
                temporary.unlink(missing_ok=True)
        return destination


def scan(folder: Path, cache: PreviewCache, cancel: Event, progress=lambda *args: None,
         ordered=None, raw_settings=None) -> Sequence:
    settings = raw_settings or cache.raw_settings
    if settings != cache.raw_settings:
        raise ValueError("RAW settings must match the preview cache settings")
    paths = ([Path(p) for p in ordered] if ordered is not None else
             sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONS),
                    key=lambda p: (natural_key(p), p.name)))
    if not paths:
        raise ValueError("No supported JPEG, PNG, TIFF or candidate RAW images found")
    result = Sequence(str(folder.resolve()))
    unavailable = (rawpy_unavailable_reason() if settings.backend == "rawpy" and any(map(is_raw, paths))
                   else None)
    if unavailable:
        # Browsing still works from embedded previews; say why processing will fail.
        result.warnings.append(unavailable)
    else:
        settings, warning = resolve_white_balance(settings, paths)
        if warning:
            result.warnings.append(warning)
    # The cache belongs to this import; previews must use the locked gains.
    cache.raw_settings = settings
    result.raw_settings = settings
    seen = set()
    numbers = {}

    def import_frame(path):
        """Runs on a pool worker: (metadata, size, thumbnail path | None, warning | None)."""
        if cancel.is_set():
            raise Cancelled()
        metadata = read_metadata(path)
        try:
            if is_raw(path):
                preview_path = cache.get(path, cancel=cancel)
                size = cache.source_sizes.get(str(preview_path))
                if size is None:
                    size = dimensions(path, settings, cancel)
            else:
                size = dimensions(path)
                cache.get(path)
            if cancel.is_set():
                raise Cancelled()
            return metadata, size, cache.get(path, True), None
        except Cancelled:
            raise
        except Exception as error:
            logging.getLogger(__name__).warning("Cannot import %s", path, exc_info=True)
            return metadata, (0, 0), None, f"{path.name}: {error}"

    # Previews are built concurrently (decoding releases the GIL); results and
    # progress stay in frame order and are reported from the calling thread.
    # Every worker has finished before this returns or raises.
    limit = (RAW_IMPORT_WORKERS if any(map(is_raw, paths)) else
             TIFF_IMPORT_WORKERS if any(p.suffix.lower() in {".tif", ".tiff"} for p in paths) else
             IMPORT_WORKERS)
    workers = max(1, min(limit, (os.cpu_count() or 2) - 1, len(paths)))
    pending = deque()
    submitted = 0
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="AstroLapse import")
    try:
        for index, path in enumerate(paths):
            if cancel.is_set():
                raise Cancelled()
            while submitted < len(paths) and len(pending) < 2 * workers:
                pending.append(pool.submit(import_frame, paths[submitted]))
                submitted += 1
            future = pending.popleft()
            while not future.done():
                if cancel.is_set():
                    raise Cancelled()
                wait((future,), timeout=0.05)
            metadata, size, thumb, warning = future.result()
            key = natural_key(path)
            if key in seen:
                result.warnings.append(f"Ambiguous filename ordering: {path.name}")
            seen.add(key)
            # Keep unreadable/missing entries, preserving the exact frame order.
            result.frames.append(str(path.resolve()))
            result.metadata.append(metadata)
            result.sizes.append(size)
            if warning:
                result.warnings.append(warning)
            match = re.match(r"^(.*?)(\d+)(\D*)$", path.name)
            if match:
                numbers.setdefault((match[1], match[3]), []).append(int(match[2]))
            progress(index + 1, len(paths), str(thumb) if thumb else "")
    finally:
        for future in pending:
            future.cancel()
        pool.shutdown(wait=True)
    valid = {size for size in result.sizes if size != (0, 0)}
    if len(valid) > 1:
        result.warnings.append("Sequence contains inconsistent image dimensions")
    for group in numbers.values():
        values = sorted(set(group))
        missing = sum(max(0, b - a - 1) for a, b in zip(values, values[1:]))
        if missing:
            result.warnings.append(f"Possible missing numbered frames: {missing}")
    return result
