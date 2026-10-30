# AstroLapse development status

Updated: 2026-10-30 (Asia/Saigon)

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

## Verification actually performed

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

- Phase 2: luminance statistics, chart, smoothing and background analysis.
- Phase 3: deflicker, EV correction, comparison and corrected image export.
- Phase 4: FFmpeg video rendering and encoder detection.
- Phase 5: RAW integration, compatibility validation and release packaging.

Recommended milestone commit: `Implement Phase 1 desktop sequence browser and project persistence`.
