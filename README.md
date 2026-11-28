# AstroLapse

Free, offline Windows tool for turning photo sequences into timelapse videos:
import JPEG/TIFF (or RAW, optionally) frames, analyse brightness, remove flicker
automatically, preview, and render up to 4K with FFmpeg. Original photos are
never modified.

AstroLapse is a hobby project, written largely with the help of an AI coding
assistant (Claude) under the author's direction and testing. It is not a
replacement for every feature of commercial tools. Bug reports and suggestions
are welcome via GitHub Issues. Licensed under the
[GNU General Public License v3.0 or later](LICENSE).

## Technical overview

Offline Windows 11 image-sequence application built with Python and PySide6.
Phases 1–4 provide folder import, thumbnails, fit-to-window previews, frame
navigation, background luminance analysis, an interactive brightness graph,
adjustable smoothing, linear-light deflicker, corrected previews, JPEG/TIFF sequence
export, FFmpeg MP4 rendering and JSON project save/load. Version 0.5 adds optional
RAW development and a Windows directory-bundle build process. Camera compatibility
and packaged execution require separate validation; see DEV_STATUS.md.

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

## Apply deflicker and export

After analysis, use **Enable Deflicker**, **Strength** and **Correction limit (EV)**
in the right panel. The green graph curve estimates corrected brightness; the
actual exported image can differ when highlights clip or pixels are quantized.
Switch **Preview** between **Original** and **Corrected** to inspect a frame.

Click **Export Images**, enter a new output folder, and choose TIFF 16-bit, TIFF
8-bit or JPEG 8-bit. The parent folder must exist; the output folder must not.
All frames are written in sequence order as `frame000001.tif` / `.jpg`, with a
`manifest.json` mapping the outputs to sources and EV corrections. Export runs
in a worker and supports cancellation. The complete folder appears only after
every frame succeeds; failure/cancellation removes private temporary output.
Existing folders and original images are never overwritten. Failed or stale
analysis must be fixed/repeated before exporting.

Correction assumes **untagged sRGB** and conservatively rejects embedded ICC
profiles and known non-sRGB declarations. Convert a copy to sRGB and remove its
embedded profile before correction; keep your original photographs. Untagged
linear TIFF is not detected automatically and must be converted first.
Exposure is multiplied in linear RGB with a shared gain per frame. Settings and
calculated EV values are saved in the project; strength zero gives zero EV and
unchanged source pixel values before format/bit-depth conversion.

## Render MP4 video

The packaged Windows release ships FFmpeg in its `ffmpeg` folder and uses it
automatically. When running from source, install an FFmpeg build that supplies
`libx264` for CPU H.264, put `ffmpeg.exe` on `PATH`, or select its full path in
**Render Video**. FFmpeg is never installed by `pip` or downloaded by AstroLapse;
the build script bundles it only with `--ffmpeg-dir` (see docs/packaging.md). Normal rendering is offline. FFprobe is useful for
development verification but is not required by the application.

After analysis, click **Render Video**, choose a new `.mp4` output path and set:

- 1080p (1920x1080) or 4K UHD (3840x2160).
- 24, 25, 30 or 60 FPS, with H.264 or H.265 when the selected build supports it.
- Auto, NVIDIA NVENC or CPU encoding; quality 0–51, lower is higher quality.
- Pad (fit with black borders) or crop (fill while trimming edges).

Encoder detection runs in the background and lists what the FFmpeg build
advertises. It does not prove an NVIDIA device/driver can encode. Auto tries the
available NVENC encoder first and replays the sequence on CPU after an encoder
failure; forced NVENC reports the failure. The actual encoder is shown after
render. Quality values are approximate across encoder families, not equal output
quality or a bitrate guarantee.

Rendering reads sources in their saved order, applies the current deflicker
settings and streams one resized RGB frame at a time into FFmpeg. It does not
create a full intermediate image sequence. Progress/cancellation run in the
background; final output appears only after success, and existing output files
are refused. Video settings are retained in `.astrolapse` projects.

Output is SDR 8-bit YUV 4:2:0, using a BT.709 matrix/primaries with the sRGB transfer
function tagged explicitly. It is not HDR or a high-bit-depth master. For external
grading, export TIFF 16-bit instead. NVENC accelerates video encoding only, not
brightness analysis, source decoding or deflicker pixel processing.

Command references: [FFmpeg command documentation](https://www.ffmpeg.org/ffmpeg-all.html)
and [FFmpeg filter documentation](https://ffmpeg.org/ffmpeg-filters.html).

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
- Cancellation takes effect between image decodes/encodes. An in-progress frame
  operation finishes first; export also waits for temporary-output cleanup.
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
- Correction preserves oriented dimensions and unsigned source precision, then
  quantizes to the chosen output depth. Exposure can clip highlights; no tone
  mapping is applied. TIFF 16-bit from an 8-bit source adds no recovered detail.
- Original previews use cached JPEGs; corrected previews read source pixels and
  can differ slightly due to display compression. Export always uses sources.
- JPEG output retains normalized EXIF where practical. TIFF export keeps safe
  text EXIF tags from JPEG/PNG sources only; arbitrary EXIF/MakerNotes, TIFF
  source metadata, XMP and GPS preservation are not guaranteed.
- Export uses a private staging folder on the destination disk; enough free
  space for the complete sequence is required. Forced process termination can
  leave `.astrolapse-export-*` folders; delete only known abandoned exports.
- Video encoders depend on the external FFmpeg build and runtime hardware/driver.
  Auto fallback may process the source sequence a second time. Cancellation waits
  for a current source decode, then terminates the encoder and removes temporary output.
- RAW decoding uses optional rawpy/LibRaw or an explicitly configured RawTherapee
  CLI with a fixed PP3. Candidate file extensions do not prove camera support.
- Windows packaging instructions are in [packaging](docs/packaging.md).
- No color-managed soft proofing or folder relocation UI.
- Synthetic tests do not establish performance for 600 full-resolution camera files.

See [user guide](docs/user_guide.md), [architecture](docs/architecture.md),
[development status](DEV_STATUS.md) and [changelog](CHANGELOG.md).
The master requirements are stored as `MASTER_REQUIREMENT.md` (singular).

## License

Copyright (C) 2026 KhanhHuynh2010

AstroLapse is free software: you can redistribute it and/or modify it under the
terms of the GNU General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later
version. It is distributed WITHOUT ANY WARRANTY; see [LICENSE](LICENSE).

FFmpeg, RawTherapee and
Python packages such as PySide6 (LGPL) are separate projects under their own
licenses; FFmpeg and RawTherapee are not included in this repository.
