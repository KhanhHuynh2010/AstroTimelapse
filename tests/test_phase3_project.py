import json
from threading import Event

from PIL import Image
import pytest

from astrolapse.core.deflicker_engine import DeflickerSettings, calculate_corrections
from astrolapse.core.luminance_analyzer import analyze_sequence
from astrolapse.core.project_manager import load_project, save_project
from astrolapse.core.sequence_manager import Sequence
from astrolapse.export.image_exporter import ExportSettings


def make_sequence(tmp_path):
    paths = []
    for index, value in enumerate((60, 90, 60, 90, 60)):
        path = tmp_path / f"{index}.png"
        Image.new("RGB", (40, 20), (value, value, value)).save(path)
        paths.append(str(path))
    sequence = Sequence(str(tmp_path), paths)
    sequence.analysis = analyze_sequence(paths, Event())
    return sequence


def test_settings_and_exposure_roundtrip(tmp_path):
    sequence = make_sequence(tmp_path)
    sequence.deflicker_settings = DeflickerSettings(enabled=True, strength=0.45, ev_limit=0.8)
    sequence.export_settings = ExportSettings(format="jpeg", bit_depth=8, jpeg_quality=92)
    project = tmp_path / "session.astrolapse"
    save_project(project, sequence, 3)
    restored, current = load_project(project)
    assert current == 3
    assert restored.deflicker_settings == sequence.deflicker_settings
    assert restored.export_settings == sequence.export_settings
    data = json.loads(project.read_text(encoding="utf-8"))
    assert data["corrections_ev"] == calculate_corrections(sequence.analysis, sequence.deflicker_settings)
    assert calculate_corrections(restored.analysis, restored.deflicker_settings) == data["corrections_ev"]


@pytest.mark.parametrize("change", ["nan", "wrong_value", "wrong_count", "missing_analysis",
                                    "bad_deflicker", "bad_export"])
def test_invalid_phase3_project_fields(tmp_path, change):
    sequence = make_sequence(tmp_path)
    project = tmp_path / "session.astrolapse"
    save_project(project, sequence, 0)
    data = json.loads(project.read_text(encoding="utf-8"))
    if change == "nan":
        data["corrections_ev"][0] = float("nan")
    elif change == "wrong_value":
        data["corrections_ev"][0] += 0.1
    elif change == "wrong_count":
        data["corrections_ev"].pop()
    elif change == "missing_analysis":
        data["analysis"] = None
    elif change == "bad_deflicker":
        data["deflicker_settings"]["strength"] = 2.0
    else:
        data["export_settings"]["bit_depth"] = 12
    project.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        load_project(project)


def test_phase2_project_defaults_and_independent_sessions(tmp_path):
    sequence = make_sequence(tmp_path)
    project = tmp_path / "old.astrolapse"
    save_project(project, sequence, 0)
    data = json.loads(project.read_text(encoding="utf-8"))
    for name in ("deflicker_settings", "export_settings", "corrections_ev"):
        data.pop(name)
    project.write_text(json.dumps(data), encoding="utf-8")
    restored, _ = load_project(project)
    assert restored.deflicker_settings == DeflickerSettings()
    assert restored.export_settings == ExportSettings()
    assert restored.analysis is not None
    other = Sequence(str(tmp_path), sequence.frames)
    assert other.deflicker_settings is not restored.deflicker_settings
    assert other.export_settings is not restored.export_settings
