import json

from PIL import Image
import pytest

from astrolapse.core.project_manager import load_project, save_project
from astrolapse.core.sequence_manager import Sequence
from astrolapse.export.video_encoder import VideoSettings


def test_video_settings_roundtrip_and_legacy_defaults(tmp_path):
    source = tmp_path / "1.jpg"
    Image.new("RGB", (40, 20)).save(source)
    sequence = Sequence(str(tmp_path), [str(source)])
    # Saving a configured executable path must not require this machine to have
    # that executable: opening a project remains available offline on other PCs.
    sequence.video_settings = VideoSettings(resolution="4k", fps=25, codec="h265",
        hardware="cpu", quality=23, fit="crop", ffmpeg_path="C:/tools/ffmpeg.exe")
    project = tmp_path / "test.astrolapse"
    save_project(project, sequence, 0)
    restored, current = load_project(project)
    assert current == 0 and restored.video_settings == sequence.video_settings
    data = json.loads(project.read_text(encoding="utf-8"))
    data.pop("video_settings")
    project.write_text(json.dumps(data), encoding="utf-8")
    restored, _ = load_project(project)
    assert restored.video_settings == VideoSettings()
    other = Sequence(str(tmp_path), [str(source)])
    assert restored.video_settings is not other.video_settings


@pytest.mark.parametrize("settings", [None, [], {"fps": 0}, {"fps": 121}, {"fps": 23.976}, {"fps": True},
    {"resolution": "8k"}, {"codec": "prores"}, {"hardware": "cuda"},
    {"quality": float("nan")}, {"fit": "stretch"}, {"ffmpeg_path": 12}])
def test_invalid_saved_video_settings(tmp_path, settings):
    project = tmp_path / "bad.astrolapse"
    project.write_text(json.dumps({"schema_version": 1, "folder": ".", "frames": ["1.jpg"],
                                   "video_settings": settings}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_project(project)
