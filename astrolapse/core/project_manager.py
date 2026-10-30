"""Versioned, atomic JSON persistence with project-relative image paths."""
import json
import os
from pathlib import Path
import tempfile

from astrolapse import __version__
from .sequence_manager import Sequence


def save_project(path: Path, sequence: Sequence, current: int):
    if path.resolve() in {Path(p).resolve() for p in sequence.frames}:
        raise ValueError("A project cannot overwrite a source image")
    data = {"schema_version": 1, "application_version": __version__,
            "folder": os.path.relpath(sequence.folder, path.parent),
            "frames": [os.path.relpath(p, path.parent) for p in sequence.frames],
            "sizes": sequence.sizes, "warnings": sequence.warnings,
            "current_frame": current}
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(data, stream, indent=2, ensure_ascii=False)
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
    return sequence, current
