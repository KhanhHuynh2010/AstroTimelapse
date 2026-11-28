"""Build the portable Windows release: embeddable Python + source + FFmpeg + CaiDat.cmd.

The release runs AstroLapse with the Python Software Foundation's signed
pythonw.exe instead of a locally built (unsigned, unknown) executable.
Packages are copied file by file from the build interpreter's installed
distributions (their RECORD lists), so the release holds exactly the versions
the test suite ran against and nothing is downloaded.

Layout of the zip:

    AstroLapse-<version>/
        CaiDat.cmd  GoCaiDat.cmd  HUONG_DAN.txt
        files/                     -> installed to %LOCALAPPDATA%\\Programs\\AstroLapse
            main.py  astrolapse/  docs/  LICENSE ...
            python/                (embeddable runtime, Lib/site-packages)
            ffmpeg/                (ffmpeg.exe, LICENSE, README.txt)
"""
import argparse
import compileall
import csv
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "scripts" / "portable"

# Installed distributions the application imports (plus their own needs).
# PySide6_WebEngine and PySide6_Pdf are not used and are left out.
DISTRIBUTIONS = ("shiboken6", "PySide6", "PySide6_Essentials", "PySide6_Addons",
                 "numpy", "pillow", "tifffile", "imagecodecs")

# Qt pieces AstroLapse does not use (it needs QtCore, QtGui, QtWidgets,
# QtMultimedia and their dependencies; QtTest is kept for diagnostics).
_UNUSED_QT = re.compile(
    r"^(Qt6?)(3D|Bluetooth|CanvasPainter|Charts|DataVisualization|Designer|Graphs|Help|HttpServer|"
    r"Labs|Location|Lottie|MultimediaQuick|NetworkAuth|Nfc|Pdf|Positioning|Qml|Quick|RemoteObjects|"
    r"Scxml|Sensors|SerialBus|SerialPort|ShaderTools|SpatialAudio|Sql|StateMachine|TextToSpeech|"
    r"UiTools|VirtualKeyboard|WebChannel|WebEngine|WebSockets|WebView|AxContainer|"
    r"Uitools|Protobuf|Grpc)", re.IGNORECASE)
_UNUSED_PYSIDE_DIRS = {"qml", "translations", "include", "typesystems", "glue", "metatypes", "doc",
                       "resources", "scripts", "examples", "QtAsyncio", "lib"}
_UNUSED_PLUGINS = {"assetimporters", "canbus", "designer", "geometryloaders", "geoservices", "position",
                   "qmltooling", "renderers", "renderplugins", "sceneparsers", "scxmldatamodel", "sensors",
                   "sqldrivers", "texttospeech", "webview", "vectorimageformats", "qmllint"}
_PYSIDE_LIBRARY_FILES = {"pyside6.abi3.lib", "pyside6qml.abi3.lib", "pyside6qml.abi3.dll"}


def _copy_distribution(name, site_packages):
    """Copy one installed distribution's files (by RECORD) into site_packages."""
    distribution = metadata.distribution(name)
    base = Path(distribution.locate_file(""))
    record = distribution.read_text("RECORD")
    if not record:
        raise RuntimeError(f"{name} has no RECORD; cannot copy it reproducibly")
    copied = 0
    for row in csv.reader(record.splitlines()):
        relative = Path(row[0])
        if relative.is_absolute() or ".." in relative.parts:
            continue  # Console scripts outside site-packages (Scripts\\*.exe) are not needed.
        if "__pycache__" in relative.parts or relative.suffix == ".pyi":
            continue
        source = base / relative
        if not source.is_file():
            continue
        target = site_packages / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        copied += 1
    return distribution.version, copied


def _prune_pyside(site_packages):
    """Remove Qt modules, tools and plugins the application never loads."""
    package = site_packages / "PySide6"
    removed = 0
    for path in list(package.iterdir()):
        if path.is_dir():
            if path.name in _UNUSED_PYSIDE_DIRS:
                shutil.rmtree(path)
                removed += 1
            continue
        if (path.suffix.lower() == ".exe" or path.name.lower() in _PYSIDE_LIBRARY_FILES
                or _UNUSED_QT.match(path.name)):
            path.unlink()
            removed += 1
    plugins = package / "plugins"
    for path in list(plugins.iterdir()) if plugins.is_dir() else []:
        if path.name in _UNUSED_PLUGINS:
            shutil.rmtree(path)
            removed += 1
    return removed


def _write_template(name, destination, replacements):
    text = (TEMPLATES / name).read_text(encoding="utf-8")
    for key, value in replacements.items():
        text = text.replace(f"@{key}@", value)
    if re.search(r"@[A-Z_]+@", text):
        raise RuntimeError(f"Unreplaced placeholder in {name}")
    # cmd.exe needs CRLF; the guide gets a BOM so Notepad shows Vietnamese correctly.
    encoding = "utf-8-sig" if name.endswith(".txt") else "ascii"
    with open(destination, "w", encoding=encoding, newline="\r\n") as handle:
        handle.write(text)


def _folder_size(path):
    return sum(file.stat().st_size for file in path.rglob("*") if file.is_file())


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ffmpeg-dir", type=Path, required=True,
                        help="FFmpeg build folder with bin\\ffmpeg.exe and LICENSE")
    parser.add_argument("--output", type=Path, default=ROOT / "dist",
                        help="Parent folder for portable-<version> (default: dist)")
    parser.add_argument("--no-zip", action="store_true", help="Skip writing the zip archive")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("Build the portable release on Windows")

    runtime = Path(sys.base_prefix)
    pth = sorted(runtime.glob("python3*._pth"))
    if not pth or not (runtime / "pythonw.exe").is_file():
        parser.error(f"{runtime} is not an embeddable Python distribution (no python3*._pth); "
                     "run this script with .runtime\\python\\python.exe")
    ffmpeg_dir = args.ffmpeg_dir.resolve()
    if not (ffmpeg_dir / "bin" / "ffmpeg.exe").is_file() or not (ffmpeg_dir / "LICENSE").is_file():
        parser.error("--ffmpeg-dir must contain bin\\ffmpeg.exe and LICENSE")

    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    release_root = args.output.resolve() / f"portable-{version}"
    release = release_root / f"AstroLapse-{version}"
    if release_root.exists():
        parser.error(f"{release_root} already exists; delete it or choose another --output")
    files = release / "files"
    python = files / "python"
    site_packages = python / "Lib" / "site-packages"
    site_packages.mkdir(parents=True)

    # 1. Embeddable runtime: top-level files only (no Scripts, no installed packages).
    for path in runtime.iterdir():
        if path.is_file() and not path.name.endswith("._pth"):
            shutil.copy2(path, python / path.name)
    # ".." puts the install folder (main.py, astrolapse\\) on sys.path.
    (python / pth[0].name).write_text(
        "\n".join([f"{pth[0].stem}.zip", ".", r"Lib\site-packages", "..", "import site", ""]),
        encoding="ascii")

    # 2. Packages, copied from this interpreter's installation.
    versions = {}
    for name in DISTRIBUTIONS:
        versions[name], count = _copy_distribution(name, site_packages)
        print(f"  {name} {versions[name]}: {count} files")
    removed = _prune_pyside(site_packages)
    print(f"  pruned {removed} unused Qt files/folders")

    # 3. Application source, documentation and licence.
    shutil.copytree(ROOT / "astrolapse", files / "astrolapse",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for name in ("main.py", "README.md", "CHANGELOG.md", "LICENSE"):
        shutil.copy2(ROOT / name, files / name)
    (files / "docs").mkdir()
    for name in ("user_guide.md",):
        shutil.copy2(ROOT / "docs" / name, files / "docs" / name)
    for name in ("AstroLapse.cmd", "AstroLapse-debug.cmd"):
        _write_template(name, files / name, {})

    # 4. FFmpeg with its licence and source-code pointer.
    (files / "ffmpeg").mkdir()
    shutil.copy2(ffmpeg_dir / "bin" / "ffmpeg.exe", files / "ffmpeg" / "ffmpeg.exe")
    for name in ("LICENSE", "README.txt"):
        if (ffmpeg_dir / name).is_file():
            shutil.copy2(ffmpeg_dir / name, files / "ffmpeg" / name)
    probe = subprocess.run([str(files / "ffmpeg" / "ffmpeg.exe"), "-hide_banner", "-version"],
                           capture_output=True, text=True, check=False)
    ffmpeg_version = probe.stdout.splitlines()[0] if probe.returncode == 0 and probe.stdout else None

    # 5. Precompile with the bundled interpreter so the first start is not slower.
    subprocess.run([str(python / "python.exe"), "-m", "compileall", "-q", "-j", "0",
                    str(files / "astrolapse"), str(site_packages)], check=True)

    information = {"application_version": version, "python": platform.python_version(),
                   "platform": platform.platform(), "packages": versions,
                   "ffmpeg_version": ffmpeg_version,
                   "distribution": "portable: embeddable Python + source; install with CaiDat.cmd"}
    (files / "build-info.json").write_text(json.dumps(information, indent=2), encoding="utf-8")

    size_kb = _folder_size(files) // 1024
    replacements = {"VERSION": version, "SIZE_KB": str(size_kb)}
    for name in ("CaiDat.cmd", "GoCaiDat.cmd", "HUONG_DAN.txt"):
        _write_template(name, release / name, replacements)
    print(f"Built {release} ({size_kb / 1024:.0f} MB installed)")

    if not args.no_zip:
        archive = shutil.make_archive(str(release_root / release.name), "zip",
                                      root_dir=release_root, base_dir=release.name)
        print(f"Wrote {archive} ({Path(archive).stat().st_size / 1e6:.0f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
