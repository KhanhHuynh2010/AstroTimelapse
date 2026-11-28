# Changelog

## 0.6.0 — shareable Windows release (2026-11-28)

- Portable release with a one-click installer: `scripts/build_portable.py`
  packs the embeddable Python runtime, the needed packages (unused Qt modules
  removed), the source and FFmpeg with `CaiDat.cmd` / `GoCaiDat.cmd` /
  `HUONG_DAN.txt` (templates in `scripts/portable`). Installs per user to
  `%LOCALAPPDATA%\Programs\AstroLapse` with Desktop/Start Menu shortcuts and a
  Settings > Apps entry. Unlike the unsigned PyInstaller exe, it runs on a PC
  with Smart App Control on (verified on the development PC).
- The bundled FFmpeg is also found in `ffmpeg\` beside `main.py` (portable layout).

- Version 0.6.0, covering everything listed below since 0.5.0 (theme, faster
  rendering, 10-bit HEVC, zoom/pan, soundtrack editor, crop framing...).
- A packaged build uses `ffmpeg\ffmpeg.exe` beside `AstroLapse.exe` when the
  FFmpeg path is blank, before looking on `PATH`; an explicit path still wins.
- `scripts/build_windows.py` gains `--ffmpeg-dir` (ships ffmpeg.exe with its
  LICENSE and README) and `--zip` (writes `AstroLapse-<version>-win64.zip`).
  Bundles now include `START_HERE.txt` for end users and the project `LICENSE`.

## Unreleased — crop framing in the viewer (2026-11-21)

- New crop list and Edit crop / Done button under the viewer. A chosen shape
  (original, 16:9, 9:16, 4:3, 3:2, 1:1, 4:5, 21:9, 2.39:1) places the largest
  crop of that shape; drag inside to move it, drag a corner to resize it with
  the shape kept. Done (and Play) show only the cropped picture.
- The crop is stored in the project's video settings as `crop_rect`
  (normalized left, top, width, height) and `crop_aspect`. Projects without
  them load unchanged (no crop). It is not part of remembered defaults.
- Rendering crops the source frame (8-bit and 10-bit paths) before fitting it
  to the output resolution; "Source size" uses the crop's pixel size. The
  render dialog shows the crop and warns when the video shape differs.
- New `astrolapse/core/crop_geometry.py` (shape math) and `tests/test_crop.py`.

## Unreleased — public release preparation (2026-11-18)

- Released under the GNU GPL v3.0 or later (`LICENSE`); `pyproject.toml`
  references it.
- README starts with a plain-language introduction and a license section, and
  no longer lists playback and zoom/pan as missing.

## Unreleased — plain crop choices (2026-11-18)

- Crop position is a choice of three named by what is kept: "Keep top — crop
  bottom", "Centre — crop top and bottom equally", "Keep bottom — crop top".
  The words switch to left/right when the crop removes the sides (vertical
  video, or frames wider than the video), judged from the first frame's size.
  A saved position between the three is kept as its own "Saved setting" entry.

## Unreleased — 1–10 video quality scale (2026-11-18)

- Render dialog quality is a 1–10 slider (10 = best, largest file) instead of
  encoder values where lower meant better. Levels map to encoder values
  14, 16, 18, 20, 22, 24, 26, 28, 31, 34 (level 10 → 1); the value is shown
  in the tooltip. Saved settings still store the encoder value, and a saved
  value off this grid is rendered unchanged until the slider is moved.

## Unreleased — Analyze button in the deflicker panel (2026-11-17)

- Analyze moved from the toolbar to the top of the right-hand deflicker panel,
  so the workflow reads top to bottom: Analyze, then adjust deflicker. F5
  still runs it. Only the deflicker controls are locked before analysis; the
  Analyze button stays available.

## Unreleased — viewer zoom and pan (2026-11-16)

- The viewer zooms with the mouse wheel (around the cursor), pans by dragging
  and toggles fit / 100% by double-click or the new button beside the speed
  control. 100% means one source pixel per screen pixel.
- When zoomed in, the current frame is loaded at full resolution (corrected
  or original) instead of the 1600 px preview; zoom and position are kept
  while browsing so frames can be compared. RAW originals stay the camera's
  embedded preview; scrubbing uses the light cached preview.

## Unreleased — 10-bit HEVC, crop position, more resolutions (2026-11-16)

- Optional 10-bit H.265 output (HEVC Main 10). Frames are piped to FFmpeg as
  16-bit RGB: 16-bit TIFF/RAW keep their precision and 8-bit sources are
  corrected into 16-bit. Checked on this machine (FFmpeg 8.1.1, Radeon
  RX 6600): hevc_amf and libx265 both produce Main 10 yuv420p10le, and a dark
  16-bit gradient keeps 69 distinct luma levels instead of 18 in 8-bit.
  hevc_nvenc 10-bit is implemented but untested (no NVIDIA GPU here). 8-bit
  remains the default and its FFmpeg command is unchanged.
- Crop position: choose which part of the picture is kept when filling the
  frame (top/left … bottom/right) instead of always the centre.
- Resolutions: 1440p, vertical 1080x1920 and 2160x3840, and source size
  (the first frame's dimensions, rounded down to even numbers).
- Render dialog: quality presets next to the numeric value, and the video
  length for the chosen frame rate.
- Projects saved earlier load unchanged (8-bit, centred crop).

## Unreleased — responsiveness (2026-11-16)

- Import builds previews for up to 8 frames at once (4 with TIFF, 2 with RAW);
  frame order, warnings and progress are unchanged. 60 synthetic 4096x2731
  JPEG frames, fresh cache: 4.6 s -> 1.3 s.
- Corrected preview: JPEG sources decode at a reduced scale for the preview,
  and while the frame slider is dragged the correction is applied to the
  cached preview; the full-precision preview follows on release. The previous
  frame stays on screen while the next one loads.
- The luminance chart is rendered once and only the cursor is redrawn while
  navigating or playing; the Frames table reuses its cells when corrections
  change.
- The app remembers the window layout, the last import/project folders and
  the last used export and video choices (resolution, FPS, codec, encoder,
  quality, fit, FFmpeg path) as defaults for new sequences. Projects keep
  their own saved settings.

## Unreleased — faster 8-bit rendering and new interface theme (2026-11-16)

- 8-bit JPEG/PNG frames are corrected inside Pillow (decode, lookup table,
  orientation) instead of through NumPy copies, which held the GIL and kept
  parallel frame preparation from scaling. Output bytes are identical to the
  reference path (tests/test_fast_path.py). Up to 8 frames are prepared at
  once for GPU encoders; CPU encoders use up to 16 threads instead of 4.
  60 synthetic 4096x2731 JPEG frames to 4K H.264 on this machine: h264_amf
  12.6 s -> 5.5 s, libx264 21.3 s -> 8.6 s.
- New dark theme (astrolapse/gui/theme.py: Fusion style, palette, stylesheet)
  and a tidier main window: grouped toolbar with Render Video as the primary
  action, section headings, restyled chart legend/axes, compact sequence
  summary (full folder path in its tooltip).
- Shortcuts: Analyze F5, Export Images Ctrl+E, Render Video Ctrl+R, Import
  Music Ctrl+M.
- Render and export dialogs propose an unused name (AstroLapse-002.mp4, …)
  instead of one that is rejected because it already exists.
- Browsing frames no longer marks the project as modified.
- Fix: the render dialog described a fixed 2 s music fade-out.

## Unreleased — soundtrack editor and app icon (2026-11-09)

- Music tab with the song's waveform (FFmpeg-decoded peaks) and a highlighted
  region the length of the video: drag it, or click the waveform, to choose
  where the music starts (trims the intro). Adjustable fade in and fade out
  (0–30 s; defaults 0 and 2 s keep earlier renders unchanged), drawn as a
  volume envelope; a playhead follows the current frame.
- Rendering seeks the music (-ss) and applies the fades with FFmpeg afade;
  playback preview starts at the same point and applies the same linear fade.
  Saved in projects; older projects load with the previous behaviour.
- Add an original "AL" night-sky icon (scripts/make_icon.py generates app.png and a
  16-256 px app.ico).
- Fix: the first music preview ignored the chosen start (seek before the file
  loaded); music preview errors are now logged and shown in the status bar, and
  importing music opens the Music tab.
- Optional application icon from astrolapse/resources/app.ico or app.png, with
  a Windows AppUserModelID so the taskbar shows it; the build script bundles it
  and uses app.ico as the executable icon.

## Unreleased — Phase 6a (2026-11-08)

- Video rendering prepares frames on a 4-worker pool (2 for RAW) while one
  writer still feeds FFmpeg strictly in frame order, with at most workers + 2
  frames in memory. Cancellation, source-change checks, stall detection,
  source-error vs FFmpeg-failure classification and teardown are unchanged.
  Output is byte-identical: with the same analysis, the 206-frame 4096x2731
  JPEG sequence at 4K/20 FPS gives the same MP4 MD5 as before; h264_amf
  87.3 s -> 29.6 s, libx264 101.4 s -> 57.4 s.
- Luminance analysis runs 4 frames in parallel (2 for RAW; results and progress
  stay in frame order) and decodes JPEGs at a reduced libjpeg DCT scale that
  still leaves at least 2 pixels per grid sample on each axis: same sequence
  37.9 s -> 8.3 s. Brightness changes by |dEV| max 0.0058 / mean 0.0031 (nearly
  constant offset; resulting deflicker corrections differ by at most 0.0017 EV),
  so the metric version is now 3 and saved v1/v2 analyses are re-analyzed.

- Add AMD AMF hardware encoding (h264_amf/hevc_amf, constant QP) as an Encoder
  choice; Auto now tries NVENC, then AMF, then CPU, reporting each fallback.
- Accept embedded ICC profiles that are measurably sRGB (4096-colour grid through
  the profile to built-in sRGB: at most 2/255, mean at most 0.1/255), such as the
  sRGB IEC61966-2.1 profile written by Lightroom Classic and Photoshop; keep it in
  exported JPEG/TIFF. Adobe RGB, P3, ProPhoto, linear, grayscale, monitor and
  unreadable profiles are still rejected, now already at analysis with a reason.
- Explain when Windows Smart App Control blocks the unsigned rawpy/LibRaw files:
  a warning at import and the reason in the export/render error dialog. Real
  rawpy tests skip with the reason instead of erroring.
- Exposure correction uses a per-code-value lookup table built with the
  reference formula: bit-identical output (tested for 8/16-bit, both byte
  orders) and 2.08 s -> 0.09 s per 12 MP ARW frame, speeding export and render.
- Video frame rate is any integer from 1 to 120 FPS (was 24/25/30/60). A Speed
  control next to Play changes it directly, also while playing (playback and
  music re-time from the frame on screen); the frame label shows the frame's
  video time and the total length at that speed.
- Export Images and Render Video are enabled as soon as a sequence is loaded;
  without an analysis they run Analyze first and then open their dialog.
- Add Play/Pause (Space) sequence playback at the video frame rate from cached
  previews, decoded ahead on background threads and paced by the clock (late
  frames dropped, early frames held). Corrected playback maps 8-bit previews
  through a lookup table identical to the export exposure formula.
- Add Import Music (toolbar and Render Video dialog). Music plays during
  playback when QtMultimedia is available and is muxed into rendered MP4 as AAC
  192 kb/s, trimmed to the video length with a 2 s fade-out or padded with
  silence. Unreadable music fails before encoding without an NVENC/CPU retry.
- Browse RAW sequences from the camera-embedded JPEG preview and read RAW
  dimensions without demosaicing; fall back to full development when absent.
  The original-preview caption states that it is the camera rendering.
- Read per-frame ISO, shutter, aperture, capture time and interval from EXIF
  (TIFF-structured RAW, TIFF, JPEG/PNG) and show them in a new Frames table
  alongside measured/target luminance and correction EV; rows navigate.
- Analyze RAW from half-size LibRaw output using the export colour pipeline
  (measured offset vs full decode about +0.002 EV, constant across frames).
- Brightness metric version 2 excludes black (below 2^-12 linear) and clipped
  pixels; version 1 depended on the pure-black pixel count. Saved version-1
  analyses still load but are discarded with a warning and must be re-analyzed.
- Fix 16-bit TIFF previews: bounded memory, round-to-nearest, MinIsWhite.
- Fix green RAW development: the default white balance is now the camera's
  as-shot white balance read from the first readable RAW at import and locked
  for every frame (no colour flicker from in-camera auto white balance). The
  RAW settings dialog offers As shot or Custom gains. 0.5 projects keep their
  explicit gains and fingerprints; a warning is shown if as-shot WB is unreadable.
- Measured on 175 Sony ILCE-7SM2 ARW files: import 189 s -> 10 s, analysis
  136 s -> 29.5 s. This does not establish support for other cameras.

## 0.5.0 — 2026-11-08

- Add optional rawpy/LibRaw and explicit RawTherapee CLI RAW development with
  fixed sequence settings, unsigned 16-bit sRGB output and clear decode errors.
- Add RAW settings UI, background rescan, project persistence and processing
  fingerprints shared by previews, analysis, corrected export and video.
- Reject RAW cache publication when source/profile changes during processing;
  record RAW settings and analysis fingerprint in image-export manifests.
- Add synthetic DNG, mocked converter and background GUI regression coverage.
- Add a Windows PyInstaller directory-bundle build script and packaging guide.
- Allow side-by-side bundles under a validated `dist` subdirectory.
- Exclude optional rawpy/LibRaw from default JPEG-workflow bundles; RAW packaging
  requires an explicit `--with-raw` flag.
- Camera RAW compatibility, real RawTherapee and clean-machine validation remain
  outstanding; build completion alone does not prove executable startup.

## 0.4.0 — 2026-11-06

- Add external FFmpeg detection and asynchronous advertised-encoder discovery.
- Render source-ordered, deflickered MP4 at 1080p/4K and 24/25/30/60 FPS with
  explicit pad/crop sizing, H.264/H.265 and CPU/NVENC selection.
- Stream corrected RGB frames with bounded buffering; supervise FFmpeg pipes,
  progress, cancellation and temporary-output cleanup without shell commands.
- Add Auto NVENC-to-CPU retry, explicit runtime failures and actual-encoder status.
- Publish only successful videos into new output paths; preserve source files
  and refuse existing output rather than silently overwriting it.
- Persist video settings while retaining compatibility with previous projects.
- Add backend, GUI, persistence and real video encode/decode tests.
- RAW integration and executable release packaging remain for Phase 5.

## 0.3.0 — 2026-11-06

- Add capped EV corrections, enable/strength controls and zero-signal safeguards.
- Apply shared exposure gain in linear sRGB with strip-based intermediates and
  exact zero-EV pixel identity; preserve unsigned 8/16-bit source precision.
- Add source-based corrected previews, original/corrected selection, current EV
  and estimated corrected brightness on the graph.
- Add background transactional JPEG 8-bit / TIFF 8/16-bit sequence export, ordered
  source manifests, cancellation, source-change checks and no-overwrite output.
- Persist validated deflicker/export settings and derived EV corrections while
  continuing to open Phase 1/2 projects.
- Reject ICC/known non-sRGB correction inputs explicitly; document color assumptions,
  clipping, preview differences and limited metadata retention.
- Add numerical, end-to-end image export, persistence and threaded GUI tests.
- Video rendering, RAW and executable packaging remain for subsequent phases.

## 0.2.0 — 2026-11-06

- Add background, cancellable luminance analysis with source-order/error retention.
- Measure linear sRGB luminance, 10% trimmed geometric brightness, mean, median,
  percentiles and dark/clipping fractions with high-precision uint16 TIFF samples.
- Add robust Gaussian local linear smoothing in EV with an adjustable odd window,
  boundary trend preservation and no interpolation across failed frames.
- Add an interactive Qt luminance chart, current-frame statistics and warnings.
- Persist validated analysis and smoothing in backward-compatible projects;
  invalidate results when source size/mtime changes.
- Add numerical, persistence and threaded GUI tests, including 600-frame analysis.
- Applied deflicker, corrected export, video and RAW remain for later phases.

## 0.1.0 — 2026-10-30

- Implement Phase 1 PySide6 desktop sequence browser.
- Add background folder import, cancellation, natural sorting and source warnings.
- Add oriented previews, unsigned TIFF 16-bit display and disk thumbnail cache.
- Add frame navigation and atomic versioned project save/load.
- Add synthetic core/GUI tests, Windows scripts and technical documentation.
- Keep Phases 2–5 outside this implementation.
