# Windows executable build

Build on 64-bit Windows with the same Python environment used to run AstroLapse.
Install application dependencies first, then install the separate build dependency:

```bat
.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-build.txt
scripts\build_windows.bat
```

The default build is intended for JPEG workflows and excludes rawpy/LibRaw even
when installed in the development interpreter. JPEG import, deflicker, image
export and FFmpeg rendering use the existing shared processing pipeline.
If RAW decoding is required later, install the optional RAW dependencies into
that interpreter and explicitly pass `--with-raw` when building.
The local development runtime under `.runtime\python` is also supported when
there is no `.venv`. The build script does not install/download dependencies.

The result is `dist\AstroLapse\AstroLapse.exe`. Keep the entire `AstroLapse`
directory together, including `_internal`, documentation and `build-info.json`.
Copying only the `.exe` will not produce a working application. This is a
PyInstaller directory bundle, not an installer and not a digitally signed release.

An existing output directory is refused by default. To replace the generated
bundle deliberately:

```bat
scripts\build_windows.bat --replace-existing
```

The script confines build/spec/output paths to the project `build` and `dist`
directories. `--replace-existing` allows PyInstaller to replace `dist\AstroLapse`;
do not store photographs, projects or other personal files in generated build
directories. Source image processing never writes originals.

For a side-by-side build without replacing an older bundle, use a single folder
name beneath `dist`:

```bat
scripts\build_windows.bat --dist-subdir release-0.5.0
```

This writes `dist\release-0.5.0\AstroLapse\AstroLapse.exe`. If replacing a previous
bundle fails with access denied, it may be partially removed; do not assume it
remains usable. A side-by-side build avoids deleting that previous directory.

## Release build for sharing

```bat
scripts\build_windows.bat --dist-subdir release-0.6.0 --ffmpeg-dir C:\ffmpeg-8.1.1 --zip
```

`--ffmpeg-dir` takes an FFmpeg build folder containing `bin\ffmpeg.exe` and
`LICENSE` (for example the gyan.dev "essentials" static build). The script copies
`ffmpeg.exe`, `LICENSE` and the build's `README.txt` (version and source-code
link, needed to meet FFmpeg's GPL terms) into `AstroLapse\ffmpeg\`. A packaged
AstroLapse uses that copy when the FFmpeg path in Render Video is blank, then
falls back to `PATH`; an explicitly selected path always wins. Running from
source never looks for a bundled copy.

`--zip` writes `AstroLapse-<version>-win64.zip` beside the bundle folder; it
unpacks into a single `AstroLapse` folder. Every bundle also contains
`START_HERE.txt` (from `docs\start_here.txt`) for end users, `LICENSE`, and
`build-info.json` with `ffmpeg_included` / `ffmpeg_version`.

Without `--ffmpeg-dir`, FFmpeg is not bundled: install a suitable build
separately and put its executable on `PATH`, or choose its path in the Render
Video dialog. Encoder availability depends on that build and actual device/driver
support. The build does not establish camera/RAW or GPU encoder compatibility.

## Verification

Run the executable directly to check its native window and file dialogs. The
application has no command-line self-test entry point. Run the automated tests
from the source environment and check the packaged application separately;
the presence of the executable alone is insufficient. A build succeeding does not prove behavior on a
clean Windows installation, a camera model, a GPU or all third-party video players.

If Windows reports `WinError 4551: An Application Control policy has blocked this
file`, the operating system prevented process creation before application startup.
Keep the artifact for review under the machine's approved application/signing
process. Do not treat build completion as a passed executable test, and do not
disable or bypass the machine's policy as part of application setup.

The current imagecodecs wheel has optional JPEG XS, Jetraw and HEIF extensions
whose external vendor DLLs are absent in the development environment. PyInstaller
reports those optional dependencies during collection. Their formats are outside
the application's advertised JPEG/PNG/unsigned-TIFF workflow; they are not added
as supported formats by creating the executable.

`build-info.json` records the interpreter/platform and dependency versions used
for this particular build. Build outputs are ignored by Git; source build
instructions remain tracked. No universal Windows compatibility is claimed.
