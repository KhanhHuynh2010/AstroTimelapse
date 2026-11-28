# AstroLapse development status

Updated: 2026-11-28 (Asia/Saigon)

## 0.6.0 portable release (2026-11-28)

Built `dist\portable-0.6.0\AstroLapse-0.6.0.zip` (136 MB; 338 MB installed).
Verified on the development PC (Smart App Control on):
- 307 passed, 2 skipped running the test suite with the portable runtime
  (PySide6/numpy/Pillow loaded from the portable site-packages).
- `CaiDat.cmd` installed in 6 s; shortcuts and the Settings > Apps entry were
  created; the Start Menu shortcut opened the main window.
- The installed copy used its own source and bundled FFmpeg and rendered a
  30-frame 1080p MP4 (NVENC failed as expected, fell back to h264_amf).
- Uninstall through the registered UninstallString removed the folder,
  shortcuts, registry entry and its TEMP copy.

Not verified: another PC; dragging/rendering by hand in the installed GUI;
SmartScreen behaviour for a zip downloaded from the Internet.

## 0.6.0 PyInstaller bundle (2026-11-28)

307 passed, 2 skipped. Built `dist\release-0.6.0-final\AstroLapse` (327 MB) and
`AstroLapse-0.6.0-win64.zip` (137 MB, zip integrity checked) with PyInstaller
6.22.3, Python 3.12.10, no rawpy, FFmpeg 8.1.1 essentials (gyan.dev) bundled.
The bundled ffmpeg.exe ran during the build (version recorded in build-info).
`dist\release-0.6.0` is a partially deleted earlier attempt (a
`--replace-existing` rebuild hit WinError 5); do not share it.

Not verified: the packaged AstroLapse.exe could not be started on the build
machine — Smart App Control blocks the unsigned executable (Application
Control policy). It must be tried on another Windows PC before wide sharing.
The build is not code-signed, so other PCs show a SmartScreen warning.

## Crop framing in the viewer (2026-11-21)

306 passed, 2 skipped. The video crop is chosen and adjusted in the viewer
(shape list, drag to move, corner drag to resize) and previewed with Done and
Play; rendering applies it to the source before scaling.

Verified 2026-11-28: a real FFmpeg (libx264) render of a 600x400 synthetic
sequence with left-half and right-half crops gave 300x200 MP4s showing the
correct region.

Not verified: by hand in the running app on a real display (drag feel, cursor
shapes). Image export ignores the crop by design.

## Usability follow-up (2026-11-17/18)

On branch `review-improvements`; 292 passed, 2 skipped.

- Analyze moved from the toolbar into the deflicker panel (F5 still works).
- Render quality is a 1–10 slider (10 = best) mapped to encoder values
  14…34; projects keep storing the encoder value.
- Crop position is three named choices (keep top / centre / keep bottom, or
  left/right when the sides are cropped) instead of a slider.

## Review follow-up: speed, interface, 10-bit, viewer zoom (2026-11-16)

Implemented on branch `review-improvements`; automated checks passing:
289 passed, 2 skipped (real-RAW tests). See CHANGELOG for details and
measurements.

- Faster 8-bit rendering (Pillow-only correction path), parallel import,
  quick scrubbing preview, cached chart, remembered app settings.
- Dark theme and tidier main window.
- 10-bit HEVC output, crop position, more resolutions, quality presets.
- Viewer zoom/pan with the full-resolution frame loaded when zoomed in.

Verified by execution: the test suite; real FFmpeg renders with h264_amf,
hevc_amf (8/10-bit) and libx265 (10-bit) inspected with ffprobe. The user
looked at the new theme in the running app (first milestone only).

Not verified:
- Everything after the first milestone has not been tried by hand in the
  running app on a real display (zoom/pan feel, the new dialog controls,
  remembered window layout); screenshots were rendered offscreen.
- Benchmarks used synthetic JPEG frames, not a real sequence.
- hevc_nvenc 10-bit (no NVIDIA GPU on this machine).
- Playback of 10-bit files in the user's players/devices and in DaVinci Resolve.

Known limitations:
- 16-bit TIFF and RAW frames still use the NumPy path for 8-bit video and did
  not get the render speed-up; 10-bit preparation is also NumPy-bound.
- Playback preview does not show the video crop or crop position.
- The Frames table is still a QTableWidget (cells are reused, not model-based).
- "Source size" output depends on the encoder accepting that size.

## Phase 6a — fast RAW browsing, frame metadata, brightness metric v2

Implemented and automated checks passing (2026-11-08): 172 passed, including
the opt-in real-file test `ASTROLAPSE_ARW_DIR=<folder> pytest tests/test_phase6a.py`
run against 3 user-supplied ILCE-7SM2 ARW files (sources unchanged).

Benchmark, 175 ILCE-7SM2 ARW (4256x2848 developed), rawpy 0.28 / LibRaw 0.22.2,
fresh preview cache: import 189.2 s -> 10.1 s; analysis 136.5 s -> 29.5 s.
On that sequence metric v1 and v2 give near-identical curves (few pure-black
pixels); v2 matters for frames with crushed blacks.

Limitations:
- The embedded JPEG is the camera rendering; it can differ in colour/tone from
  the corrected preview, which is the configured RAW development.
- Displayed RAW dimensions come from LibRaw; with the RawTherapee backend they
  describe LibRaw's development, not necessarily RawTherapee's output size.
- Metadata is read from the primary EXIF directory via tifffile/Pillow; non-TIFF
  RAW containers (e.g. CR3) show n/a. Metadata is not yet used for correction.

White balance fix (same date): default rawpy development used unit gains
(1,1,1,1) and looked green. As-shot gains are now locked from the first RAW;
verified on the ILCE-7SM2 sequence (gains R 2.398, B 1.910 from DSC00636.ARW)
by the opt-in real-file test and a visual comparison with the camera preview.
LibRaw output has no camera tone curve, so it looks darker/flatter than the
embedded JPEG. Automated result after the fix: 178 passed with ASTROLAPSE_ARW_DIR.

Playback and music (same date): 190 passed (3 consecutive full runs), including
real FFmpeg 8.1.1 renders where 0.7 s and 5 s music both yield 2.0 s AAC audio
for 48 frames at 24 FPS (checked with ffprobe). Playback on the 175-frame ARW
sequence (offscreen, cached previews): 24 FPS original 7.31 s for 7.29 s ideal,
30 FPS corrected 5.84 s / 5.83 s, 60 FPS corrected 2.92 s / 2.92 s with 7 frames
dropped. Music preview was verified with a generated WAV (QMediaPlayer, muted);
audible output and PyInstaller bundling of QtMultimedia are not yet verified.

2026-11-09: Smart App Control (state On) blocks rawpy's unsigned _rawpy .pyd and
raw_r.dll (Code Integrity events 3033/3077), so ARW analysis fails on this
machine; browsing still works from embedded previews. Chosen workaround: the
Lightroom route (export sRGB TIFF/JPEG, then deflicker/render in AstroLapse).
sRGB ICC acceptance verified on the user's real Lightroom Classic 15.2 and
Photoshop 27.0 exports (10 files: analysis, 16-bit TIFF export, CPU render;
sources byte-identical). Automated: 212 passed, 4 skipped (rawpy blocked /
ARW folder not set).

Hardware note (2026-11-09): this machine's GPU is an AMD Radeon RX 6600
(Win32_VideoController), not the RTX 4070 Super listed in MASTER_REQUIREMENT.md;
NVENC fails with CUDA_ERROR_NO_DEVICE. AMF verified: real 4K H.264 and HEVC
integration tests pass; user's 206-frame 4096x2731 JPEG sequence at 4K/20 FPS:
h264_amf 80.3 s, libx264 95.7 s (frame preparation is now the bottleneck);
analysis 33.8 s. Automated: 216 passed, 4 skipped.

Performance (2026-11-09): parallel frame preparation for render and parallel,
DCT-draft JPEG analysis (metric v3). Same 206-frame sequence, same machine and
script, before -> after: analysis 37.9 s -> 8.3 s; 4K/20 FPS h264_amf
87.3 s -> 29.6 s; libx264 101.4 s -> 57.4 s (this run's baseline was slower
than the earlier 33.8/80.3/95.7 s measurement). Rendered MP4s are
byte-identical to the old code for the same analysis (MD5, AMF and CPU);
outputs decode fully with 206 frames. Draft analysis vs full decode: |dEV| max
0.0058, mean 0.0031; corrections differ by <= 0.0017 EV. Parallel RAW
analysis/render (2 workers) is not yet verified on real RAW (rawpy blocked here). Automated: 227
passed, 4 skipped.

Next: Phase 6b XMP keyframes for Lightroom Classic, 6c exposure-ramp (Holy Grail)
compensation from EXIF, 6d second-pass visual deflicker.

## Phase 5 — implemented, release validation partial

### Current delivery preference: JPEG workflow (2026-11-08)

The requested deliverable uses JPEG input and does not require RAW decoding.
Default packaging now explicitly excludes rawpy/LibRaw even when installed in
the build interpreter. Optional RAW source support remains available for future
use; packaging it requires `--with-raw`. The JPEG build is separate from the
earlier RAW-enabled bundle at `dist/release-0.5.0-jpeg/AstroLapse`.

JPEG/TIFF processing and FFmpeg regression checks after this packaging change:
**91 passed in 20.17 seconds**. PyInstaller completed with exit code 0 in about
47 seconds; `.runtime/build-0.5.0-jpeg.log` records the build. Verified version
0.5.0 metadata (`rawpy_included=false`, `libraw_version=null`) and absence of
rawpy/LibRaw files in the bundle. Compile and diff checks passed.

JPEG executable startup is still blocked before application entry by Windows
Application Control, WinError 4551. Launch report:
`.runtime/bundle-launch-release-0.5.0-jpeg.json`. Omitting RAW does not resolve
the machine's application policy. No packaged GUI success is claimed.

Application version 0.5.0 adds optional rawpy/LibRaw decoding, explicit
RawTherapee CLI/PP3 conversion, fixed RAW settings UI, background rescans and
backward-compatible project persistence. Oriented uint16 sRGB pixels enter the
shared analysis/correction/export pipeline. PP3 content fingerprints invalidate
analysis/cache; source/profile changes during preview prevent stale cache writes.
Image-export manifests include RAW settings and the analysis fingerprint.

Review on 2026-11-08 fixed RAW preview cache publication across profile changes,
forwarded cancellation through thumbnail cache generation and removed a packaging
guide claim about a nonexistent command-line self-test. Added a regression for
the cache race and RAW export manifest assertions. Updated README, user guide,
architecture, changelog and application/package versions.

Verification on 2026-11-08:

- `.runtime\python\python.exe -m pytest -q`: **163 passed in 28.53 seconds**.
  No tests skipped. Includes real rawpy synthetic DNG and FFmpeg integrations;
  converter mocks do not establish real RawTherapee compatibility.
- `.runtime\python\python.exe -m compileall -q astrolapse main.py scripts/build_windows.py`:
  passed.
- RAW DNG integration tests rerun after adding manifest assertions: **2 passed
  in 0.36 seconds**.
- `git diff --check`: passed (only Git CRLF conversion notices).
- Windows PyInstaller build: completed; version 0.5.0 bundle is at
  `dist/release-0.5.0/AstroLapse`, including rawpy 0.28.0 / LibRaw 0.22.2.
  Log: `.runtime/build-0.5.0-side-by-side.log`. FFmpeg is not bundled.
- Packaged process launch: **blocked before startup**, `WinError 4551: An
  Application Control policy has blocked this file`. Report:
  `.runtime/bundle-launch-0.5.0.json`. No packaged GUI success is claimed.

The initial replacement build failed with WinError 5 while deleting the old
`dist/AstroLapse/_internal/imagecodecs/licenses/LICENSE-heif`. That older folder
may be incomplete and must not be used as this release. Added `--dist-subdir`
for side-by-side bundles; the successful bundle was built in a new directory.
PowerShell stderr redirection surfaced a NativeCommandError despite PyInstaller's
successful COLLECT and build-complete messages; the new executable, versioned
build-info and complete directory bundle were checked separately.
Optional imagecodecs vendor DLL warnings do not establish support for those
additional formats. Windows policy approval/signing under the machine's normal
administrative process remains necessary to test the blocked executable.

Remaining Phase 5 acceptance work: real Sony ARW/camera samples, real RawTherapee
CLI, successful NVENC hardware encoding, native interactive GUI/file dialogs,
600 full-resolution camera frames with peak-RAM/timing measurements, and a clean
Windows machine. Synthetic DNG success is not a camera compatibility statement.
Unit rawpy WB gains are not calibrated white balance. RAW metadata retention is
not implemented. No installer/signing is provided; FFmpeg remains external.

Historical sections below describe their respective milestone, not current RAW
or packaging availability. Suggested milestone commit after review:
`Add RAW pipeline and Windows bundle with regression validation`.

## Phase 4 — implemented and automated checks passing

- Application version 0.4.0; no new pip dependencies. FFmpeg is an external
  executable selected explicitly or discovered on PATH; ffprobe is test-only.
- Render Video dialog with 1080p/4K, 24/25/30/60 FPS, H.264/H.265, pad/crop,
  quality and Auto/NVENC/CPU settings; asynchronous supported-encoder discovery.
- Source-depth correction followed by one-frame RGB24 streaming to FFmpeg,
  without a full intermediate image sequence or sequence-sized RAM allocation.
- Hidden, argument-list subprocesses, supervised pipe writer/readers, encoded
  frame progress, cancellation, source-change checks and private output cleanup.
- Auto retries CPU from the first frame after NVENC process failure; forced
  NVENC reports errors. Actual encoder and fallback details are shown in the GUI.
- Publish only a complete new MP4; existing output/source files are never passed
  as FFmpeg output destinations. Windows final rename refuses existing paths.
- Backward-compatible video settings persistence; opening projects does not
  require the configured executable to exist on this machine.

Verification performed on 2026-11-06:

`.runtime\python\python.exe -m pytest -q`

**Result: 126 passed in 25.43 seconds.** All Phase 1–3 regressions passed.
`.runtime\python\python.exe -m compileall -q astrolapse main.py` and
`git diff --check` also succeeded for this milestone.

New coverage includes settings/legacy projects, safe FFmpeg commands, encoder
selection/fallback, new/late output protection, errors/source changes, mocked
blocked-pipe cancellation and subprocess termination, background GUI rendering,
safe dialog detection/close/cancel, compact diagnostic status and setting restore.

Real FFmpeg/ffprobe **8.1.1 essentials Windows build** was used for five integration
checks (none skipped locally):

- H.264/libx264 1920x1080 pad and crop, and 3840x2160 pad, at 24 FPS.
  Each video contains eight synthetic frames; every frame was decoded and checked
  for exact count/order, aspect behavior, dimensions, FPS and yuv420p metadata.
  A colored edge marker distinguishes true crop from stretching.
- H.265/libx265, three synthetic frames at 1080p/30 FPS, decoded successfully.
- Auto H.264, three frames: advertised NVENC failed at runtime with
  `CUDA_ERROR_NO_DEVICE`; CPU fallback completed with an explicit warning.
- Source hashes and no-leftover-temporary-output checks passed.

Successful NVIDIA encoding is **not verified**: this execution environment did
not expose a CUDA-capable device. Advertised NVENC is not proof of runtime support.
The 4K checks use short sequences of small generated source images; performance,
peak RAM and long-run stability for 600 full-resolution camera frames are unverified.

The video settings dialog was rendered after real encoder detection and visually
inspected at `.runtime/phase4-render-dialog.png`. Relevant encoder summaries and
controls fit the 650x540 dialog. Tests use Qt offscreen; native interactive GUI,
file dialogs, actual player/display color and an executable build remain unverified.

Phase 4 limitations:

- External FFmpeg build/encoder availability is required. It is not bundled,
  installed or downloaded by AstroLapse; missing executables produce clear errors.
- Video is SDR 8-bit YUV420P limited range, BT.709 matrix/primaries and sRGB
  transfer metadata. It is not HDR/10-bit output or a color-managed proof.
- Correction runs at source precision; resizing occurs after 8-bit sRGB
  quantization. Video is silent and does not carry source image EXIF/XMP metadata.
- CPU CRF and NVENC quality values are approximate across encoders; quality 0
  uses NVENC constant QP0 rather than CQ0 (which means automatic there). The
  dialog's 1–10 scale only selects 14…34; other values (e.g. 0) are reachable
  only from older saved settings and are kept until the slider is moved.
- Cancellation stops the child to unblock pipe writes, then waits for an active
  source decode/correction/resize to finish. A 120-second inactivity watchdog is
  paused while source preparation runs. A forced process exit can leave an owned
  `.astrolapse-video-*.mp4` temporary file.
- Auto fallback can read/process the sequence twice. NVENC does not accelerate
  luminance analysis, source decoding or deflicker pixel processing.
- Phase 3 input-color and metadata limitations still apply. RAW and executable
  release packaging remain unimplemented.

## Historical Phase 3 milestone — implemented and automated checks passing

- Application version at this milestone was 0.3.0; no new runtime dependencies.
- Validated enabled/strength/EV-limit settings, capped EV calculation, zero-signal
  safeguard and unchanged integer pixels for zero-EV correction.
- Shared linear-sRGB exposure gain with row-strip intermediates, preserving
  unsigned 8/16-bit precision and EXIF-oriented output dimensions.
- Background corrected preview, original/corrected selection, current EV and
  estimated corrected graph curve; request tokens suppress stale preview results.
- Background JPEG 8-bit / TIFF 8/16-bit export into new-only folders. Source order,
  numbered filenames and source/EV/settings manifest are preserved.
- Private staging, cancellation/failure cleanup, source size/mtime revalidation
  and Windows destination rename prevent partial publication and overwrites.
- Backward-compatible deflicker/output settings and derived EV persistence.
- No original source file is opened for writing. Export errors stop the sequence
  instead of silently skipping a failed frame.

Verification performed on 2026-11-06:

`.runtime\python\python.exe -m pytest -q`

**Result: 78 passed in 21.07 seconds.** All Phase 1/2 regressions passed, with
new coverage for EV formula/limits/strength, linear RGB gain, zero-EV identity,
clipping, uint16 precision, EXIF orientation, known color-metadata rejection,
JPEG/TIFF decode and output depths, metadata, new-folder protection, cancellation,
disk errors, source changes, settings persistence and saved-EV validation.

End-to-end checks generate flicker plus a gradual one-EV ramp, analyze sources,
export real uint16 TIFFs, reanalyze output and verify residual flicker is below
8% of its original standard deviation in the interior test region while retaining
the ramp slope. A separate 600-frame mixed JPEG/TIFF test imports/analyzes/exports
all frames, compares oriented source pixels against every output at zero strength,
and verifies source hashes and exact output order. These are small synthetic
images, not full-resolution camera performance measurements.

GUI checks cover actual original/corrected pixels, strength=0, disable/reset,
settings restore, stale-preview suppression, background image export with an
active GUI timer, errors/cancellation and nonblocking close during active preview.
An offscreen 100-frame synthetic night-sky sequence was rendered and visually
inspected at `.runtime/phase3-gui-agent-preview.png`; controls and graph fit the
1200x800 layout. Native interactive Windows testing remains unverified.

`.runtime\python\python.exe -m compileall -q astrolapse main.py` and
`git diff --check` also succeeded for the Phase 3 milestone.

Phase 3 limitations:

- Correction assumes sRGB and rejects all embedded ICC profiles plus known
  non-sRGB transfer/primaries declarations. Untagged linear TIFF cannot be
  inferred; convert copies to untagged sRGB first.
- Global smoothing remains scene-dependent. Exposure clips bright pixels;
  no tone mapping/highlight reconstruction is applied. Green graph values are
  estimates before clipping/quantization, not remeasured output statistics.
- Original preview uses JPEG cache; corrected preview reads sources, so small
  compression differences can be visible. Corrected preview is not color-managed.
- Metadata retention is partial: JPEG normalized EXIF where practical; TIFF safe
  text tags from JPEG/PNG sources. TIFF source EXIF/XMP/GPS/MakerNotes preservation
  is not guaranteed. Only the first TIFF page is processed.
- Full source/output arrays remain one-frame allocations; full-resolution peak
  RAM, decode time and extended camera-sequence stress testing are unverified.
- Cancellation waits for active frame processing and staging cleanup. A forced
  process termination may leave private staging folders. Export requires disk
  space for the complete sequence and refuses existing destination folders.
- Source size/mtime invalidation is not a content hash. Windows no-overwrite
  directory rename behavior is used; cross-platform publication is unverified.
- Video rendering was subsequently added in Phase 4 above; RAW integration and
  executable release packaging remain outstanding.

## Historical Phase 2 milestone — implemented and automated checks passing

- Background cancellable per-frame luminance analysis, with progress and live navigation.
- Linear sRGB luminance from bounded source samples, independent of lossy display previews.
- Unsigned TIFF 16-bit measurement without uint8 quantization; grayscale/RGB and planar RGB.
- Robust trimmed log brightness, mean/median/P10/P90 and black/clipping fractions.
- Adjustable robust Gaussian local linear smoothing in EV, preserving linear EV
  trends at boundaries. Failed frames retain positions and split target curves.
- Clickable Qt luminance chart, current-frame cursor, statistics and error details.
- Backward-compatible project analysis/settings persistence and size/mtime invalidation.
- No new dependencies. Application version at this milestone was 0.2.0.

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
- Cancellation waits for the current decode or smoothing pass. Pixel exposure
  correction and image export were subsequently added in Phase 3 above.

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

- Phase 5: RAW integration, compatibility validation and release packaging.

Phases 3–4 milestone commit message:
`Add deflicker image export and FFmpeg video rendering`.
