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
    parser.add_argument("--ffmpeg-dir", type=Path,
                        help="FFmpeg build folder (with bin\\ffmpeg.exe and LICENSE) to ship in the bundle")
    parser.add_argument("--zip", action="store_true",
                        help="Also write AstroLapse-<version>-win64.zip next to the bundle folder")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    ffmpeg_files = []
    if args.ffmpeg_dir is not None:
        ffmpeg_dir = args.ffmpeg_dir.resolve()
        executable_source = ffmpeg_dir / "bin" / "ffmpeg.exe"
        if not executable_source.is_file() or not (ffmpeg_dir / "LICENSE").is_file():
            parser.error("--ffmpeg-dir must contain bin\\ffmpeg.exe and LICENSE")
        # The licence and the build's README (version, source-code link) travel with the binary.
        ffmpeg_files = [executable_source, ffmpeg_dir / "LICENSE"]
        if (ffmpeg_dir / "README.txt").is_file():
            ffmpeg_files.append(ffmpeg_dir / "README.txt")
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
    for source in (root / "README.md", root / "CHANGELOG.md", root / "LICENSE"):
        shutil.copy2(source, destination / source.name)
    shutil.copy2(root / "docs" / "start_here.txt", destination / "START_HERE.txt")
    ffmpeg_version = None
    if ffmpeg_files:
        bundled = destination / "ffmpeg"
        bundled.mkdir(exist_ok=True)
        for source in ffmpeg_files:
            shutil.copy2(source, bundled / source.name)
        probe = subprocess.run([str(bundled / "ffmpeg.exe"), "-hide_banner", "-version"],
                               capture_output=True, text=True, check=False)
        ffmpeg_version = probe.stdout.splitlines()[0] if probe.returncode == 0 and probe.stdout else None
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
                   "ffmpeg_included": bool(ffmpeg_files),
                   "ffmpeg_version": ffmpeg_version,
                   "distribution": "PyInstaller onedir; keep the whole folder together"}
    (destination / "build-info.json").write_text(json.dumps(information, indent=2), encoding="utf-8")
    print(f"Built {executable}")
    print(f"Distribute the entire {destination} folder, including _internal.")
    if args.zip:
        archive = distribution_root / f"AstroLapse-{application_version}-win64"
        if archive.with_suffix(".zip").exists():
            archive.with_suffix(".zip").unlink()
        # The archive holds the AstroLapse folder itself, so it unpacks into one folder.
        written = shutil.make_archive(str(archive), "zip", root_dir=distribution_root, base_dir="AstroLapse")
        print(f"Wrote {written}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
