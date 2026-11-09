from pathlib import Path
from threading import Event
import hashlib
import json

import numpy as np
from PIL import Image
import pytest
import tifffile

from astrolapse.core.image_loader import load_preview
from astrolapse.core.sequence_manager import scan, PreviewCache, Cancelled
from astrolapse.core.project_manager import save_project, load_project


def make_image(path, size=(40, 20)):
    Image.new("RGB", size, (70, 100, 160)).save(path)


def test_order_warnings_and_source_preservation(tmp_path):
    source = tmp_path / "photos"
    source.mkdir()
    for name in ("frame10.jpg", "frame2.jpg", "frame1.jpg"):
        make_image(source / name)
    make_image(source / "frame3.png", (20, 20))
    (source / "frame4.jpg").write_bytes(b"broken")
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
    sequence = scan(source, PreviewCache(tmp_path / "cache"), Event())
    assert [Path(p).name for p in sequence.frames] == [
        "frame1.jpg", "frame2.jpg", "frame3.png", "frame4.jpg", "frame10.jpg"]
    assert any("inconsistent" in w for w in sequence.warnings)
    assert any("missing numbered" in w for w in sequence.warnings)
    assert any("frame4.jpg" in w for w in sequence.warnings)
    assert before == {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}


def test_cancel_and_empty(tmp_path):
    cache = PreviewCache(tmp_path / "cache")
    with pytest.raises(ValueError, match="No supported"):
        scan(tmp_path, cache, Event())
    make_image(tmp_path / "1.jpg")
    cancel = Event()
    cancel.set()
    with pytest.raises(Cancelled):
        scan(tmp_path, cache, cancel)


@pytest.mark.parametrize("rgb", [False, True])
def test_16bit_tiff(tmp_path, rgb):
    shape = (30, 50, 3) if rgb else (30, 50)
    data = np.full(shape, 32768, dtype=np.uint16)
    path = tmp_path / "16bit.tif"
    tifffile.imwrite(path, data, photometric="rgb" if rgb else "minisblack")
    preview = load_preview(path, (20, 20))
    assert preview.size == (20, 12)
    # 32768 / 257 = 127.5: round to nearest, as every other 16-to-8-bit path does.
    assert preview.getpixel((0, 0)) == (128, 128, 128)
    sequence = scan(tmp_path, PreviewCache(tmp_path / "cache"), Event())
    assert sequence.sizes == [(50, 30)]
    assert not sequence.warnings


def test_orientation_and_cache_invalidation(tmp_path):
    path = tmp_path / "oriented.jpg"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (40, 20)).save(path, exif=exif)
    assert load_preview(path).size == (20, 40)
    cache = PreviewCache(tmp_path / "cache")
    first = cache.get(path)
    assert cache.get(path) == first
    make_image(path, (80, 40))
    assert cache.get(path) != first


def test_project_roundtrip_and_missing_files(tmp_path):
    source = tmp_path / "photos"
    source.mkdir()
    make_image(source / "frame1.jpg")
    make_image(source / "frame2.jpg")
    cache = PreviewCache(tmp_path / "cache")
    sequence = scan(source, cache, Event())
    path = tmp_path / "night.astrolapse"
    save_project(path, sequence, 1)
    restored, current = load_project(path)
    assert restored.frames == sequence.frames
    assert current == 1
    (source / "frame1.jpg").unlink()
    reopened = scan(Path(restored.folder), cache, Event(), ordered=restored.frames)
    assert len(reopened.frames) == 2
    assert "frame1.jpg" in reopened.warnings[0]
    with pytest.raises(ValueError, match="source image"):
        save_project(Path(sequence.frames[1]), sequence, 0)


@pytest.mark.parametrize("data", [[], {"schema_version": 9},
    {"schema_version": 1, "frames": []},
    {"schema_version": 1, "folder": ".", "frames": ["a.jpg"], "current_frame": -1}])
def test_invalid_project(tmp_path, data):
    path = tmp_path / "bad.astrolapse"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        load_project(path)


def test_600_frames(tmp_path):
    source = tmp_path / "photos"
    source.mkdir()
    for i in range(600):
        make_image(source / f"frame{i}.jpg", (64, 32))
    sequence = scan(source, PreviewCache(tmp_path / "cache"), Event())
    assert len(sequence.frames) == 600
    assert Path(sequence.frames[-1]).name == "frame599.jpg"
    assert not sequence.warnings
