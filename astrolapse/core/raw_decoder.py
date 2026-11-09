"""Optional RAW development with explicit, sequence-consistent processing.

RAW filename extensions are candidates, not camera/format compatibility claims.
Both backends return oriented, gamma-encoded sRGB uint16 RGB pixels. External
RawTherapee is selected explicitly and requires a validated fixed PP3 profile.
"""
import configparser
from dataclasses import asdict, dataclass, replace
import hashlib
import importlib
import io
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from threading import Event
import time

import numpy as np
import tifffile

RAW_EXTENSIONS = frozenset({".arw", ".dng", ".nef", ".nrw", ".cr2", ".cr3", ".raf",
                            ".rw2", ".orf", ".pef", ".srw", ".raw"})
_CONVERTER_TIMEOUT = 600.0


class RawDecodeError(ValueError):
    """The configured decoder cannot safely develop this source RAW."""


@dataclass(frozen=True)
class RawSettings:
    backend: str = "rawpy"
    rawtherapee_path: str = ""
    pp3_path: str = ""
    # In "first_frame" mode these gains are resolved at import from the camera's
    # as-shot white balance of the first readable RAW and then locked for every
    # frame, so per-frame auto white balance cannot cause colour flicker.
    white_balance: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
    white_balance_source: str = "first_frame"
    white_balance_reference: str = ""

    def __post_init__(self):
        if self.backend not in ("rawpy", "rawtherapee"):
            raise ValueError("RAW backend must be rawpy or rawtherapee")
        if self.white_balance_source not in WHITE_BALANCE_SOURCES:
            raise ValueError("RAW white balance source must be first_frame or custom")
        if (not isinstance(self.white_balance_reference, str) or "\0" in self.white_balance_reference or
                (self.white_balance_source == "custom" and self.white_balance_reference)):
            raise ValueError("Invalid RAW white balance reference")
        for name in ("rawtherapee_path", "pp3_path"):
            value = getattr(self, name)
            if not isinstance(value, str) or "\0" in value:
                raise ValueError(f"Invalid RAW {name}")
        if not isinstance(self.white_balance, (list, tuple)) or len(self.white_balance) != 4:
            raise ValueError("RAW white balance requires four multipliers in R, G, B, G2 order")
        try:
            valid = all(type(value) in (int, float) and math.isfinite(value) and 0 < value <= 32
                        for value in self.white_balance)
        except OverflowError:
            valid = False
        if not valid:
            raise ValueError("RAW white balance multipliers must be finite within (0, 32]")
        object.__setattr__(self, "white_balance", tuple(float(value) for value in self.white_balance))

    def to_dict(self):
        data = asdict(self)
        data["white_balance"] = list(self.white_balance)
        return data

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise ValueError("Invalid RAW settings")
        # 0.5 projects stored explicit gains without a source; they always used them.
        if "white_balance" in data and "white_balance_source" not in data:
            data = {**data, "white_balance_source": "custom"}
        try:
            return cls(**data)
        except TypeError as error:
            raise ValueError("Invalid RAW settings") from error

    def cache_key(self):
        """Include PP3 contents so changing a profile cannot reuse old previews."""
        data = {"pipeline_version": 1, **self.to_dict()}
        if self.white_balance_source == "custom":
            # Keep pre-0.6 fingerprints, and therefore saved analyses, valid.
            del data["white_balance_source"], data["white_balance_reference"]
        if self.backend == "rawtherapee":
            try:
                data["pp3_sha256"] = hashlib.sha256(Path(self.pp3_path).read_bytes()).hexdigest()
            except OSError:
                data["pp3_sha256"] = "missing"
        serialized = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


    @property
    def white_balance_resolved(self):
        return self.white_balance_source == "custom" or bool(self.white_balance_reference)


WHITE_BALANCE_SOURCES = ("first_frame", "custom")
_RESOLVE_ATTEMPTS = 10


def camera_white_balance(raw):
    """Normalize LibRaw's as-shot multipliers to R, G, B, G2 gains with G = 1."""
    try:
        values = [float(value) for value in raw.camera_whitebalance][:4]
    except (AttributeError, TypeError, ValueError):
        return None
    if len(values) < 3 or not all(math.isfinite(v) and v > 0 for v in values[:3]):
        return None
    green = values[1]
    second = values[3] if len(values) > 3 and math.isfinite(values[3]) and values[3] > 0 else green
    gains = (values[0] / green, 1.0, values[2] / green, second / green)
    return gains if all(0 < gain <= 32 for gain in gains) else None


def resolve_white_balance(settings, paths):
    """Lock as-shot gains from the first readable RAW; return (settings, warning)."""
    raw_paths = [p for p in paths if is_raw(p)]
    if settings.backend != "rawpy" or settings.white_balance_source != "first_frame" or not raw_paths:
        return settings, None
    rawpy = _rawpy_module()
    if rawpy is not None:
        for path in raw_paths[:_RESOLVE_ATTEMPTS]:
            try:
                with rawpy.imread(str(path)) as raw:
                    gains = camera_white_balance(raw)
            except Exception:
                gains = None
            if gains is not None:
                return replace(settings, white_balance=gains,
                               white_balance_reference=Path(path).name), None
    return (replace(settings, white_balance=(1.0, 1.0, 1.0, 1.0), white_balance_reference=""),
            "Camera as-shot white balance could not be read from the first RAW frames; "
            "each frame uses its own as-shot white balance. Choose custom gains to lock it")


def is_raw(path):
    return Path(path).suffix.lower() in RAW_EXTENSIONS


def raw_diagnostics():
    """Report installed versions; their presence never proves camera support."""
    try:
        module = importlib.import_module("rawpy")
    except (ImportError, OSError) as error:
        return {"rawpy_available": False, "rawpy_version": None, "libraw_version": None,
                "message": f"rawpy is unavailable: {error}"}
    version = getattr(module, "libraw_version", "unknown")
    if isinstance(version, (list, tuple)):
        version = ".".join(map(str, version))
    return {"rawpy_available": True, "rawpy_version": str(getattr(module, "__version__", "unknown")),
            "libraw_version": str(version),
            "message": "Decoder installed; individual camera/RAW variants still require validation"}


def _unavailable_message(error):
    if "Application Control" in str(error):
        return ("Windows Smart App Control blocked the RAW decoder (the rawpy/LibRaw files are not "
                "code-signed), so RAW frames cannot be analyzed, exported or rendered. Turn off Smart "
                "App Control, or export 16-bit TIFF from Lightroom and import those instead.")
    return (f"rawpy/LibRaw is unavailable ({error}). Install requirements-raw.txt or select a "
            "configured RawTherapee CLI backend.")


def rawpy_unavailable_reason():
    """None when rawpy imports; otherwise a user-facing explanation."""
    try:
        importlib.import_module("rawpy")
    except (ImportError, OSError) as error:
        return _unavailable_message(error)
    return None


def _check_cancel(cancel):
    if cancel.is_set():
        # Import lazily: Sequence factories import RawSettings during startup.
        from .sequence_manager import Cancelled
        raise Cancelled()


def _validate_pixels(pixels):
    if (not isinstance(pixels, np.ndarray) or pixels.dtype.kind != "u" or pixels.dtype.itemsize != 2 or
            pixels.ndim != 3 or pixels.shape[2] != 3 or not pixels.shape[0] or not pixels.shape[1]):
        raise RawDecodeError("RAW decoder must return unsigned 16-bit opaque RGB pixels")
    return np.ascontiguousarray(pixels, dtype=np.uint16)


def _decode_rawpy(path, settings, cancel, half_size=False):
    try:
        rawpy = importlib.import_module("rawpy")
    except (ImportError, OSError) as error:
        raise RawDecodeError(_unavailable_message(error)) from error
    try:
        with rawpy.imread(str(path)) as raw:
            _check_cancel(cancel)
            gains = settings.white_balance
            if not settings.white_balance_resolved:
                # Unresolved as-shot mode (e.g. a single-file decode): this file's own WB.
                gains = camera_white_balance(raw)
                if gains is None:
                    raise RawDecodeError(f"{path.name}: no camera as-shot white balance; "
                                         "choose custom white balance gains")
            pixels = raw.postprocess(output_bps=16, output_color=rawpy.ColorSpace.sRGB,
                gamma=(2.4, 12.92), use_camera_wb=False, use_auto_wb=False,
                user_wb=list(gains), no_auto_bright=True,
                adjust_maximum_thr=0.0, bright=1.0, exp_shift=1.0,
                exp_preserve_highlights=0.0, half_size=bool(half_size))
    except RawDecodeError:
        raise
    except Exception as error:
        _check_cancel(cancel)
        diagnostics = raw_diagnostics()
        raise RawDecodeError(f"{path.name}: rawpy/LibRaw could not decode this RAW "
            f"(rawpy {diagnostics['rawpy_version']}, LibRaw {diagnostics['libraw_version']}): {error}. "
            "This camera/RAW variant may be unsupported; use a configured external converter") from error
    _check_cancel(cancel)
    return _validate_pixels(pixels)


def _validated_profile(content):
    """Check the settings required for consistent, full-size sRGB conversion.

    This validates the configured PP3, not every behavior of arbitrary converter
    versions. Other manual edits are allowed and apply identically to all frames.
    """
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    parser.optionxform = str
    try:
        parser.read_string(content.decode("utf-8-sig"))
        if parser.getboolean("Exposure", "Auto"):
            raise ValueError("Auto exposure must be disabled")
        if parser.getboolean("Exposure", "HistogramMatching"):
            raise ValueError("HistogramMatching must be disabled")
        if not parser.getboolean("White Balance", "Enabled") or parser.get("White Balance", "Setting") != "Custom":
            raise ValueError("White Balance must be enabled with Setting=Custom")
        for key in ("Temperature", "Green", "Equal"):
            value = parser.getfloat("White Balance", key)
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"Invalid fixed White Balance {key}")
        if parser.get("Color Management", "OutputProfile") not in {"RTv4_sRGB", "RT_sRGB"}:
            raise ValueError("OutputProfile must be the built-in RTv4_sRGB or RT_sRGB")
        # Older PP3 versions can override the output TRC independently of the
        # profile name. Never accept a custom gamma as sRGB based on its name.
        if parser.getboolean("Color Management", "Freegamma", fallback=False):
            raise ValueError("Custom output gamma must be disabled")
        if parser.get("Color Management", "Gammafree", fallback="default") != "default":
            raise ValueError("Output gamma override must use default")
        for section in ("Crop", "Resize"):
            if parser.getboolean(section, "Enabled"):
                raise ValueError(f"{section} must be disabled to preserve source dimensions")
    except (configparser.Error, UnicodeError, ValueError) as error:
        raise RawDecodeError(f"RawTherapee PP3 requires fixed custom white balance, disabled Auto/"
            f"HistogramMatching, disabled Crop/Resize and built-in sRGB output: {error}") from error
    return content


def _resolve_converter(configured):
    if not configured:
        raise RawDecodeError("Select the full path to RawTherapee's CLI executable")
    executable = shutil.which(configured)
    if not executable:
        raise RawDecodeError("RawTherapee CLI was not found; select its executable path")
    executable = Path(executable).resolve()
    if os.name == "nt" and executable.suffix.lower() != ".exe":
        raise RawDecodeError("Select RawTherapee's CLI .exe, not a batch/script file")
    return str(executable)


def _stop_process(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)


def _orient(pixels, orientation):
    if orientation == 1:
        return pixels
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
    raise RawDecodeError("External converter returned invalid orientation metadata")


def _decode_rawtherapee(path, settings, cancel):
    executable = _resolve_converter(settings.rawtherapee_path)
    try:
        profile = _validated_profile(Path(settings.pp3_path).read_bytes())
    except OSError as error:
        raise RawDecodeError("Select an existing RawTherapee PP3 profile") from error
    # The profile snapshot prevents a simultaneous editor change from altering
    # this conversion. No default or per-source sidecar profile is loaded.
    with tempfile.TemporaryDirectory(prefix="astrolapse-raw-") as directory:
        root = Path(directory).resolve()
        if root.parent != Path(tempfile.gettempdir()).resolve() or not root.name.startswith("astrolapse-raw-"):
            raise RuntimeError("Unexpected RAW temporary directory")
        profile_path, output = root / "fixed.pp3", root / "decoded.tif"
        profile_path.write_bytes(profile)
        options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        with (root / "converter.log").open("w+b") as logfile:
            process = subprocess.Popen([executable, "-q", "-o", str(output), "-p", str(profile_path),
                "-t", "-b16", "-c", str(path)], stdin=subprocess.DEVNULL,
                stdout=logfile, stderr=subprocess.STDOUT, **options)
            deadline = time.monotonic() + _CONVERTER_TIMEOUT
            try:
                while process.poll() is None:
                    _check_cancel(cancel)
                    if time.monotonic() > deadline:
                        raise RawDecodeError("RawTherapee conversion timed out")
                    cancel.wait(0.05)
                _check_cancel(cancel)
                if process.returncode:
                    logfile.seek(0, os.SEEK_END)
                    logfile.seek(max(0, logfile.tell() - 4000))
                    detail = logfile.read().decode("utf-8", "replace")
                    raise RawDecodeError(f"RawTherapee could not decode {path.name}: {detail}")
            finally:
                _stop_process(process)
        if not output.is_file():
            raise RawDecodeError("RawTherapee did not produce its requested TIFF output")
        with tifffile.TiffFile(output) as tif:
            if len(tif.pages) != 1:
                raise RawDecodeError("RawTherapee output must contain one RGB frame")
            page = tif.pages[0]
            if page.photometric != 2 or page.extrasamples:
                raise RawDecodeError("RawTherapee output must be opaque RGB")
            pixels = page.asarray()
            if page.planarconfig == 2 and pixels.ndim == 3:
                pixels = np.moveaxis(pixels, 0, -1)
            orientation = page.tags.get(274)
            pixels = _orient(pixels, int(orientation.value) if orientation else 1)
            # The explicit PP3 requests built-in sRGB conversion. Its generated
            # ICC tag is not copied into the normalized in-memory raster.
            pixels = _validate_pixels(pixels)
        _check_cancel(cancel)
        return pixels


def decode_raw(path, settings=None, cancel=None, half_size=False):
    """Develop one RAW without modifying it or silently changing backends.

    ``half_size`` asks LibRaw for 2x2-binned output with the same colour and
    tone pipeline; it is intended for measurement, never for exported pixels.
    The RawTherapee backend has no equivalent option and always decodes fully.
    """
    path = Path(path).resolve()
    settings = RawSettings() if settings is None else RawSettings.from_dict(settings.to_dict())
    cancel = Event() if cancel is None else cancel
    _check_cancel(cancel)
    if not is_raw(path):
        raise RawDecodeError(f"Not a recognized RAW filename extension: {path.suffix}")
    if not path.is_file():
        raise RawDecodeError(f"RAW source does not exist: {path}")
    if settings.backend == "rawpy":
        return _decode_rawpy(path, settings, cancel, half_size)
    return _decode_rawtherapee(path, settings, cancel)


_MIN_PREVIEW_WIDTH = 640
# LibRaw flip codes; PIL's ROTATE_90 is counter-clockwise.
_FLIP_TRANSPOSE = {3: "ROTATE_180", 5: "ROTATE_90", 6: "ROTATE_270"}


def _rawpy_module():
    try:
        return importlib.import_module("rawpy")
    except (ImportError, OSError):
        return None


def _tiff_ifd0_jpeg(path):
    """Read the IFD0 JPEG of TIFF-structured RAWs (e.g. Sony ARW) without rawpy."""
    with tifffile.TiffFile(path) as tif:
        tags = tif.pages[0].tags
        offset, length = tags.get(513), tags.get(514)
        if not offset or not length:
            return None
        offset, length = int(np.ravel(offset.value)[0]), int(np.ravel(length.value)[0])
    if offset <= 0 or not 0 < length <= 64 * 1024 * 1024:
        return None
    with open(path, "rb") as stream:
        stream.seek(offset)
        data = stream.read(length)
    return data if len(data) == length and data[:2] == bytes((0xFF, 0xD8)) else None


def raw_dimensions(path):
    """Return LibRaw's developed (width, height) without demosaicing, or None."""
    rawpy = _rawpy_module()
    if rawpy is None:
        return None
    try:
        with rawpy.imread(str(path)) as raw:
            sizes = raw.sizes
            width, height, flip = int(sizes.width), int(sizes.height), int(sizes.flip)
    except Exception:
        return None
    if width <= 0 or height <= 0:
        return None
    return (height, width) if flip in (5, 6) else (width, height)


def extract_embedded_preview(path):
    """Return the camera-rendered JPEG preview embedded in a RAW, or None.

    This is the camera's own rendering (its tone curve, white balance and
    picture profile), not the configured RAW development. It is suitable for
    browsing only; analysis and correction always use the RAW decoder.
    """
    from PIL import Image, ImageOps

    data, flip = None, 0
    rawpy = _rawpy_module()
    if rawpy is not None:
        try:
            with rawpy.imread(str(path)) as raw:
                flip = int(raw.sizes.flip)
                thumb = raw.extract_thumb()
                if thumb.format == rawpy.ThumbFormat.JPEG:
                    data = bytes(thumb.data)
        except Exception:
            data = None
    if data is None:
        try:
            data = _tiff_ifd0_jpeg(path)
        except Exception:
            data = None
    if data is None:
        return None
    try:
        with Image.open(io.BytesIO(data)) as image:
            orientation = image.getexif().get(274, 1)
            image.load()
            if orientation not in (None, 1):
                image = ImageOps.exif_transpose(image)
            elif flip in _FLIP_TRANSPOSE:
                image = image.transpose(getattr(Image.Transpose, _FLIP_TRANSPOSE[flip]))
            image = image.convert("RGB")
    except Exception:
        return None
    if max(image.size) < _MIN_PREVIEW_WIDTH:
        return None
    return image
