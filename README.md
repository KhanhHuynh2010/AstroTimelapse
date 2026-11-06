# AstroLapse

Offline Windows 11 image-sequence application built with Python and PySide6.
Phases 1–2 provide folder import, thumbnails, fit-to-window previews, frame
navigation, background luminance analysis, an interactive brightness graph,
adjustable smoothing and JSON project save/load. Deflicker application and export
are planned for subsequent phases.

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
use Qt's offscreen platform with actual background threads. Analysis tests cover
linear-light measurements, dark TIFF 16-bit precision, robust outlier handling,
alternating flicker, natural EV ramps, failed-frame gaps, cancellation, source
preservation, saved analysis validation and source-change invalidation.

## Analyze brightness

After importing a sequence, click **Analyze**. The graph shows measured brightness
in blue and a smoothed target in gold, on an EV axis (`log2` of linear luminance).
Click the graph to navigate. Change **Smoothing window** (odd, 3–501 frames) to
recompute the target in the background using existing measurements. Larger windows
remove longer variations and can suppress real lighting changes. **Cancel analysis**
keeps the previous result. Save the project to retain analysis and window settings.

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
- Analysis samples at most 512 by 512 source pixels per frame, independently of
  the lossy display cache. TIFF 16-bit values remain high precision when measuring.
  TIFF decoding can still allocate a full frame; sampling can miss small features.
- Analysis assumes sRGB transfer/primaries for RGB and grayscale, including TIFF.
  Embedded ICC profiles are not transformed; linear TIFF or other color spaces
  require conversion before analysis. Transparent images, CMYK and unsupported
  sample formats remain in the sequence with explicit analysis errors.
- Brightness uses a 10% trimmed log-luminance mean; the target uses robust Gaussian
  local linear fitting in EV. It cannot reliably distinguish all scene changes,
  clouds or illumination events. Mostly black/clipped frames trigger warnings.
- Saved analysis is invalidated when source size/mtime changes. This is not a
  content hash and cannot detect edits preserving both attributes.
- No RAW, applied deflicker, corrected export or video rendering yet.
- No playback, free zoom/pan, color-managed soft proofing or folder relocation UI.
- Synthetic tests do not establish performance for 600 full-resolution camera files.

See [user guide](docs/user_guide.md), [architecture](docs/architecture.md),
[development status](DEV_STATUS.md) and [changelog](CHANGELOG.md).
The master requirements are stored as `MASTER_REQUIREMENT.md` (singular).
