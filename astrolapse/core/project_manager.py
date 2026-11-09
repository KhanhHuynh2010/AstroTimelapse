"""Versioned, atomic JSON persistence with project-relative image paths."""
import json
import math
import os
from pathlib import Path
import tempfile

from astrolapse import __version__
from .sequence_manager import Sequence
from .luminance_analyzer import Analysis, validate_window
from .deflicker_engine import DeflickerSettings, calculate_corrections
from astrolapse.export.image_exporter import ExportSettings
from astrolapse.export.video_encoder import VideoSettings
from .raw_decoder import RawSettings


def save_project(path: Path, sequence: Sequence, current: int):
    if path.resolve() in {Path(p).resolve() for p in sequence.frames}:
        raise ValueError("A project cannot overwrite a source image")
    validate_window(sequence.smoothing_window)
    settings = DeflickerSettings.from_dict(sequence.deflicker_settings.to_dict())
    export_settings = ExportSettings.from_dict(sequence.export_settings.to_dict())
    video_settings = VideoSettings.from_dict(sequence.video_settings.to_dict())
    raw_settings = RawSettings.from_dict(sequence.raw_settings.to_dict())
    data = {"schema_version": 1, "application_version": __version__,
            "folder": os.path.relpath(sequence.folder, path.parent),
            "frames": [os.path.relpath(p, path.parent) for p in sequence.frames],
            "sizes": sequence.sizes, "warnings": sequence.warnings,
            "current_frame": current, "smoothing_window": sequence.smoothing_window,
            "analysis": sequence.analysis.to_dict() if sequence.analysis else None,
            "deflicker_settings": settings.to_dict(),
            "export_settings": export_settings.to_dict(),
            "video_settings": video_settings.to_dict(),
            "raw_settings": raw_settings.to_dict(),
            "corrections_ev": calculate_corrections(sequence.analysis, settings)
                if sequence.analysis else None}
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(data, stream, indent=2, ensure_ascii=False, allow_nan=False)
        temporary.replace(path)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


def load_project(path: Path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ValueError("Unsupported project format or version")
    frames = data.get("frames")
    if not isinstance(frames, list) or not frames or not all(isinstance(p, str) and p for p in frames):
        raise ValueError("Project must contain an ordered list of image paths")
    if not isinstance(data.get("folder"), str):
        raise ValueError("Invalid source folder")
    current = data.get("current_frame", 0)
    if type(current) is not int or not 0 <= current < len(frames):
        raise ValueError("Invalid current frame")
    sequence = Sequence(str((path.parent / data["folder"]).resolve()),
                        [str((path.parent / p).resolve()) for p in frames])
    sequence.smoothing_window = data.get("smoothing_window", 21)
    validate_window(sequence.smoothing_window)
    sequence.deflicker_settings = DeflickerSettings.from_dict(data.get("deflicker_settings", {}))
    sequence.export_settings = ExportSettings.from_dict(data.get("export_settings", {}))
    sequence.video_settings = VideoSettings.from_dict(data.get("video_settings", {}))
    sequence.raw_settings = RawSettings.from_dict(data.get("raw_settings", {}))
    if data.get("analysis") is not None:
        sequence.analysis = Analysis.from_dict(data["analysis"], len(frames))
        if sequence.analysis.window != sequence.smoothing_window:
            raise ValueError("Analysis smoothing window mismatch")
        expected = calculate_corrections(sequence.analysis, sequence.deflicker_settings)
        saved = data.get("corrections_ev", expected)
        if not isinstance(saved, list) or len(saved) != len(expected):
            raise ValueError("Invalid saved exposure corrections")
        for actual, computed in zip(saved, expected):
            if computed is None:
                if actual is not None:
                    raise ValueError("Failed frame cannot have an exposure correction")
            elif (type(actual) not in (int, float) or not math.isfinite(actual) or
                    not math.isclose(actual, computed, rel_tol=1e-10, abs_tol=1e-10)):
                raise ValueError("Saved exposure corrections do not match analysis/settings")
        if not sequence.analysis.matches_sources(sequence.frames, sequence.raw_settings):
            sequence.analysis = None
            sequence.warnings.append("Saved analysis discarded because sources, RAW settings or the analysis method changed; analyze again")
    elif data.get("corrections_ev") is not None:
        raise ValueError("Exposure corrections require saved analysis")
    return sequence, current
