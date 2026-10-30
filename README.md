# AstroLapse

Offline Windows 11 image-sequence browser built with Python and PySide6.
Phase 1 provides folder import, thumbnails, fit-to-window previews, frame
navigation and JSON project save/load. Phase 2 and later are not implemented.

## Run on Windows

Install Python 3.12 64-bit with the Python launcher, then run:

```bat
scripts\setup_windows.bat
scripts\run_windows.bat
```

This development workspace also contains a local Python runtime under `.runtime`.
`scripts\run_windows.bat` uses it if no `.venv` exists. It is ignored by Git.
Installation requires internet access; normal application use is offline.

## Tests

```bat
.venv\Scripts\python.exe -m pytest -q
```

For the locally provisioned runtime:

```bat
.runtime\python\python.exe -m pytest -q
```

Tests generate their own temporary images, including 600 small JPEG frames,
grayscale/RGB TIFF 16-bit images, oriented JPEGs and corrupted files. GUI tests
use Qt's offscreen platform with actual background threads.

## Build

`scripts\build_windows.bat` provides a PyInstaller directory build process.
Packaging has not been executed or validated. No executable release is claimed.

## Scope and limitations

- JPEG, PNG, unsigned 8-bit/16-bit TIFF; folder import is nonrecursive.
- Only the first page of multipage TIFF is previewed.
- TIFF 16-bit values are scaled to 8-bit for display; source data stays unchanged.
- TIFF decoding may allocate one complete source frame at a time. Full sequences
  are never retained in RAM; previews are limited to 1600 by 1000 pixels.
- Cache uses the OS application cache directory and grows on disk. It can be
  deleted while the application is closed; previews regenerate on next import.
- Cancellation takes effect between image decodes. An in-progress decode finishes first.
- Missing/corrupt frames remain in the ordered sequence with warnings.
- No RAW, luminance analysis, deflicker, corrected export or video rendering yet.
- No playback, free zoom/pan, color-managed soft proofing or folder relocation UI.
- Synthetic tests do not establish performance for 600 full-resolution camera files.

See [user guide](docs/user_guide.md), [architecture](docs/architecture.md),
[development status](DEV_STATUS.md) and [changelog](CHANGELOG.md).
The master requirements are stored as `MASTER_REQUIREMENT.md` (singular).
