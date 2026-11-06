# AstroLapse development status

Updated: 2026-11-06 (Asia/Saigon)

## Phase 2 — implemented and automated checks passing

- Background cancellable per-frame luminance analysis, with progress and live navigation.
- Linear sRGB luminance from bounded source samples, independent of lossy display previews.
- Unsigned TIFF 16-bit measurement without uint8 quantization; grayscale/RGB and planar RGB.
- Robust trimmed log brightness, mean/median/P10/P90 and black/clipping fractions.
- Adjustable robust Gaussian local linear smoothing in EV, preserving linear EV
  trends at boundaries. Failed frames retain positions and split target curves.
- Clickable Qt luminance chart, current-frame cursor, statistics and error details.
- Backward-compatible project analysis/settings persistence and size/mtime invalidation.
- No new dependencies. Application version is now 0.2.0.

Verification performed on 2026-11-06:

`.runtime\python\python.exe -m pytest -q`

**Result: 24 passed in 6.36 seconds.** Includes all Phase 1 regressions and new
analysis tests for constant exposure, alternating flicker, linear EV ramps,
bright spatial/temporal outliers, zero luminance, JPEG/PNG/TIFF consistency,
TIFF 16-bit dark signals, corrupt/missing frames, cancellation, source hashes,
legacy/new project roundtrips and invalid/stale saved analysis. GUI tests cover
600-frame background analysis with an active GUI timer, graph click navigation,
measurement reuse for smoothing, save/reopen and transactional cancellation.

`.runtime\python\python.exe -m compileall -q astrolapse main.py` and
`git diff --check` also succeeded for this milestone.

An offscreen 100-frame synthetic night-sky sequence was imported, analyzed and
rendered to `.runtime/phase2-preview.png`; the screenshot was visually inspected.
The smoke script explicitly loaded Segoe UI as in the Phase 1 environment.
Native interactive Windows testing and full-resolution performance remain unverified.

Analysis limitations:

- Assumes sRGB transfer/primaries for RGB/grayscale, including TIFF; does not
  transform embedded ICC profiles or infer whether TIFF is linear.
- Transparent, CMYK, signed/floating-point and unsupported channel layouts produce
  explicit per-frame analysis errors. Only the first TIFF page is measured.
- Samples at most 512 by 512 pixels per source; decoding may allocate a full frame.
  Sampling can miss small features. Source size/mtime checks are not content hashes.
- Global brightness cannot reliably classify every scene cut/cloud/illumination
  event. Mostly black/clipped frames are flagged. Short segments smooth weakly.
- Cancellation waits for the current decode or smoothing pass. No pixel exposure
  correction, corrected export, video, RAW or packaged executable yet.

## Phase 1 — implemented and automated checks passing

- PySide6 dark desktop window and sequence metadata browser.
- Background nonrecursive JPEG/PNG/TIFF folder import with progress/cancellation.
- Natural frame sorting; warnings for corrupt/missing images, ambiguous ordering,
  inconsistent dimensions and identifiable gaps in numbered files.
- EXIF-oriented fit-to-window previews and disk-cached thumbnails.
- Previous/next, arrow-key, slider and thumbnail navigation.
- Versioned `.astrolapse` save/load with ordered image paths, metadata and current frame.
- Atomic saves, source overwrite protection and unsaved-session prompts.
- Missing source frames retain their positions when reopening projects.
- Windows setup/run/build scripts and English documentation.

## Historical Phase 1 verification (2026-10-30)

Environment: Windows, locally provisioned Python 3.12.10, PySide6 6.12.0,
Pillow 12.3.0, NumPy 2.5.4, tifffile 2026.10.15, pytest 9.2.0.

Final command: `.runtime\python\python.exe -m pytest -q`

**Result: 14 passed in 9.09 seconds.**

Coverage includes natural sorting, numbered gaps, mixed dimensions, corrupt files,
source-content hashes, cancellation, cache invalidation, EXIF orientation,
unsigned grayscale/RGB TIFF 16-bit previews, invalid projects, save/load roundtrip,
missing source files, source-overwrite protection, 600-frame core import and
600-frame threaded GUI import with an active GUI timer. GUI tests also exercise
preview rendering, navigation, project reopening and transactional cancellation.

`.runtime\python\python.exe -m compileall -q astrolapse main.py` succeeded.

An offscreen window was rendered and its screenshot visually inspected at
`.runtime/phase1-preview.png`. Qt offscreen exposed no system fonts, so the
smoke-render script explicitly loaded the installed Segoe UI font. This is a test
environment detail; native Windows font rendering has not been manually verified.

Issues corrected during implementation: project reopening incorrectly marking
the session dirty; duplicate source decoding for thumbnails; potential concurrent
cache temporary-file collisions; source overwrite risk; excessive sidebar width.

## Remaining validation and limitations

- Native interactive Windows GUI/file-dialog testing remains to be performed.
  Automated GUI tests ran on Windows using Qt's offscreen platform.
- Test sequences contain small generated images; full-resolution 600-frame
  camera-sequence timing, peak RAM and extended stress testing remain unverified.
- One TIFF frame may be fully decoded in memory; only unsigned 8/16-bit TIFF
  and the first TIFF page are supported. Display is 8-bit and not color-managed.
- Cache grows on disk; delete the application cache while closed to reclaim it.
- Cancellation waits for the current image decode. Folder relocation, selected-file
  import, playback and free zoom/pan are not included in this Phase 1 scope.
- PyInstaller build script is supplied but has not been executed. No packaged
  executable or camera/RAW/encoder compatibility is claimed.

## Subsequent phases — not started

- Phase 3: deflicker, EV correction, comparison and corrected image export.
- Phase 4: FFmpeg video rendering and encoder detection.
- Phase 5: RAW integration, compatibility validation and release packaging.

Recommended milestone commit: `Add Phase 2 linear luminance analysis and interactive target graph`.
