"""Build a Windows onedir bundle using the interpreter running this script."""
import argparse
from importlib import import_module, metadata, util
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tomllib


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replace-existing", action="store_true",
                        help="Replace only the generated dist/AstroLapse bundle")
    parser.add_argument("--dist-subdir", default="",
                        help="Optional single directory name under dist for a side-by-side build")
    parser.add_argument("--with-raw", action="store_true",
                        help="Include optional rawpy/LibRaw; omitted by default for JPEG workflows")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if args.dist_subdir and (args.dist_subdir in {".", ".."} or
            any(character in args.dist_subdir for character in '/\\:<>"|?*') or
            args.dist_subdir.endswith((".", " "))):
        parser.error("--dist-subdir must be a single directory name under dist")
    distribution_root = root / "dist"
    if args.dist_subdir:
        distribution_root /= args.dist_subdir
    destination = distribution_root / "AstroLapse"
    if os.name != "nt":
        parser.error("Build the Windows executable on Windows")
    generated_paths = (root / "dist", distribution_root, destination, root / "build",
                       root / "build" / "pyinstaller",
                       root / "build" / "pyinstaller" / "AstroLapse",
                       root / "build" / "spec")
    for generated in generated_paths:
        if generated.resolve() != generated:
            parser.error(f"Generated build paths must not be links or junctions: {generated}")
    if destination.exists() and not args.replace_existing:
        parser.error(f"{destination} already exists; use --replace-existing to rebuild it")
    if util.find_spec("PyInstaller") is None:
        parser.error("Install requirements-build.txt with this Python interpreter first")

    command = [sys.executable, "-m", "PyInstaller", "--onedir", "--windowed",
               "--name", "AstroLapse", "--paths", str(root),
               "--distpath", str(distribution_root),
               "--workpath", str(root / "build" / "pyinstaller"),
               "--specpath", str(root / "build" / "spec"),
               "--collect-all", "imagecodecs"]
    resources = root / "astrolapse" / "resources"
    if resources.is_dir() and any(resources.iterdir()):
        # Bundle icon/resources; the .ico also becomes the executable's icon.
        command += ["--add-data", f"{resources}{os.pathsep}astrolapse/resources"]
        if (resources / "app.ico").is_file():
            command += ["--icon", str(resources / "app.ico")]
    raw_available = args.with_raw and util.find_spec("rawpy") is not None
    if args.with_raw and not raw_available:
        parser.error("--with-raw requires the optional requirements-raw.txt dependency")
    if raw_available:
        # RAW is imported lazily; include its extension, LibRaw DLLs and metadata.
        command += ["--collect-all", "rawpy"]
    else:
        command += ["--exclude-module", "rawpy"]
    if args.replace_existing:
        command.append("--noconfirm")
    command.append(str(root / "main.py"))
    result = subprocess.run(command, cwd=root, check=False)
    if result.returncode:
        return result.returncode
    executable = destination / "AstroLapse.exe"
    if not executable.is_file():
        raise RuntimeError("PyInstaller completed without producing AstroLapse.exe")
    documentation = destination / "docs"
    documentation.mkdir(exist_ok=True)
    for source in (root / "README.md", root / "CHANGELOG.md"):
        shutil.copy2(source, destination / source.name)
    for name in ("user_guide.md", "packaging.md"):
        shutil.copy2(root / "docs" / name, documentation / name)
    packages = ("PyInstaller", "PySide6", "numpy", "Pillow", "tifffile", "imagecodecs", "rawpy")
    versions = {}
    for package in packages:
        if package == "rawpy" and not raw_available:
            versions[package] = None
            continue
        try:
            versions[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            versions[package] = None
    application_version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    libraw_version = list(import_module("rawpy").libraw_version) if raw_available else None
    information = {"application_version": application_version,
                   "python": platform.python_version(), "platform": platform.platform(),
                   "packages": versions, "rawpy_included": raw_available,
                   "libraw_version": libraw_version,
                   "ffmpeg_included": False,
                   "distribution": "PyInstaller onedir; keep the whole folder together"}
    (destination / "build-info.json").write_text(json.dumps(information, indent=2), encoding="utf-8")
    print(f"Built {executable}")
    print(f"Distribute the entire {destination} folder, including _internal.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
