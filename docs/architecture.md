# AstroLapse architecture

Phase 5 adds `core/raw_decoder.py` and `gui/raw_dialog.py`. Optional rawpy/LibRaw
or an explicit RawTherapee CLI/PP3 backend produces oriented uint16 sRGB RGB.
RAW settings are immutable snapshots passed through import, preview, analysis,
image export and video workers. Project schema version 1 gains optional
`raw_settings`, defaulting for existing projects. Analysis and preview cache keys
include processing settings and PP3 content hashes; export validates the analysis
fingerprint before publication and records RAW settings in its manifest.
Profile/source changes during preview prevent publication under the old cache key.
Converter execution uses a private temporary directory, fixed profile snapshot,
argument-list subprocess, timeout and cooperative process termination.
rawpy decoding itself cannot be interrupted mid-call. Decoder/profile validation
does not establish compatibility with particular cameras or converter versions.
Windows packaging uses `scripts/build_windows.py` and optional PyInstaller,
excluding rawpy/LibRaw by default for JPEG workflows. Including rawpy requires
the explicit `--with-raw` option and an installed decoder; FFmpeg is not bundled.

- `core/image_loader.py`: source decoding and EXIF orientation; display-only
  unsigned TIFF conversion with tifffile/NumPy and JPEG/PNG with Pillow.
- `core/sequence_manager.py`: deterministic natural ordering, metadata, warning
  detection, cooperative cancellation and disk-backed previews/thumbnails.
- `core/project_manager.py`: version-1 JSON validation and atomic project writes.
  Saves relative source paths, ordered frames, sequence metadata, current frame
  and application version. Opening rescans metadata and warnings to reflect source changes.
- `core/luminance_analyzer.py`: source sampling, sRGB linearization, Rec.709
  luminance weights, robust frame statistics and target smoothing; independent of
  Qt. No display JPEG cache is used for measurement. uint16 TIFF is normalized
  directly without conversion to uint8. Source profiles are not transformed.
  Whole-frame sampling does not require EXIF rotation. Working statistical arrays
  contain at most 512 by 512 samples; decoding still requires one source image.
- `gui/main_window.py`: desktop controls, import/preview QThreads and session state.
  Widgets and QPixmap are only touched on the GUI thread. Preview workers emit QImage.
- `gui/image_viewer.py`: aspect-ratio-preserving fit-to-window display.
- `gui/luminance_chart.py`: QPainter EV graph, failed-frame gaps, current-frame
  cursor, estimated corrected curve and click navigation, without a plotting dependency.
- `core/deflicker_engine.py`: validated settings, exposure calculations, full
  source decoding with oriented unsigned pixels and row-strip linear exposure.
- `export/image_exporter.py`: sequential JPEG/TIFF export, source-change checks,
  ordered manifest, cancellation and temporary-folder publishing.
- `gui/deflicker_panel.py` and `gui/export_dialog.py`: controls and output settings.
- `export/video_encoder.py`: external FFmpeg discovery, encoder enumeration,
  validated video settings, corrected RGB streaming and transactional MP4 output.
- `gui/video_dialog.py`: video settings and asynchronous encoder discovery.

Import is transactional: a complete scan replaces the current session; cancellation
or folder-level failure retains it. Failed individual frames remain in the sequence.
No source image is opened for writing. Save rejects overwriting a referenced image.
Cache keys include source path, file size, modification time and cache version.
Thumbnail generation reuses the disk preview instead of decoding source pixels twice.
Rapid navigation coalesces pending requests and never creates an unbounded work queue.

Analysis uses a 10% two-sided trimmed mean of log2 linear luminance, exponentiated
back to linear units. Each frame also stores arithmetic mean, median, P10/P90,
zero-signal fraction and near-clipping fraction. A 1e-10 floor prevents log(0);
it is a numerical safeguard, not recovered detail in black pixels.

The target is a Gaussian-weighted local linear fit in EV with three Tukey
bisquare reweighting updates. The odd window is 3–501 frames; Gaussian sigma is
max(window/6, 1). Truncated local fits preserve constant and linear EV trends at
boundaries. Failed frames have null statistics and split the target into separate
segments, retaining exact source order. Smoothing never fills failed-frame gaps.
Short segments offer little suppression; global scene changes remain ambiguous.

Import and analysis run in separate QThreads, one session-changing operation at
a time. Analysis is transactional: cancellation/fatal errors retain the previous
result, while per-frame errors remain visible. Navigation and previews stay
available during analysis. Window changes reuse measurements and run smoothing
in a worker. Cancellation takes effect between decodes and after smoothing.

The version-1 project schema gains optional smoothing/analysis fields; old
projects default to window 21 with no analysis. Analysis has its own version and
strict finite/range/count validation. Source size and nanosecond modification
time signatures invalidate stale results on reopening or reuse. Signatures do
not replace content hashing. New saves reject nonfinite JSON values. Originals
remain read-only throughout import and analysis.

Phase 3 calculates `strength * clip(log2(target/original), -limit, +limit)`.
Disabled deflicker and zero strength give exact zero EV for readable frames;
failed frames retain null correction. Black frames at the numerical floor receive
zero EV because no brightness can be recovered. The green curve is the unclipped
estimate `original * 2**EV`; actual image clipping/quantization is not modeled.

Pixel correction decodes sRGB to linear RGB, multiplies every channel by the
same `2**EV`, clips to display range, re-encodes sRGB and rounds to the source
unsigned depth. Row strips bound floating intermediates; full source and output
arrays remain one-frame allocations. Zero EV returns an exact pixel copy.
Correction precedes output bit-depth conversion and preview downsampling.
Only opaque unsigned 8/16-bit RGB/grayscale is supported; orientation is baked
into pixels without reducing uint16 precision. ICC and known non-sRGB metadata
are rejected conservatively. Arbitrary untagged linear TIFF cannot be identified.

Import, analysis, corrected preview and export workers keep pixel processing off
the GUI thread. Pending preview requests coalesce; generation/request identities
prevent an older source/mode/settings result from replacing a newer request.
Export freezes session-changing controls and snapshots processing settings.

Projects add optional `deflicker_settings`, `export_settings` and `corrections_ev`
fields to schema version 1. Old projects receive defaults. Saved corrections
are checked against recomputation from analysis/settings; untrusted inconsistent
or nonfinite values are rejected. Size/mtime changes invalidate saved analysis.

Export requires valid current analysis for every source and creates a private
`.astrolapse-export-*` sibling staging directory. It checks source signatures
before/after each frame and before publishing. A failed/cancelled run removes
only that verified staging path. Completed output is renamed to a new destination;
Windows rename refuses an existing destination. Numbered filenames preserve exact
order; `manifest.json` records source mappings, EV and export settings. Metadata
retention is limited to normalized JPEG EXIF and safe text tags for TIFF from
JPEG/PNG sources. Source TIFF structural tags are not copied. No originals are
opened for writing and no existing output folder is reused.

Phase 4 uses an external FFmpeg executable, discovered from a configured path
or `PATH`. No Python FFmpeg binding or additional pip dependency is needed.
Encoder enumeration reports advertised names only. H.264 maps to libx264 or
h264_nvenc; H.265 maps to libx265 or hevc_nvenc. Auto selects NVENC when advertised,
then retries from the first source using CPU after an encoding failure. Forced
NVENC reports its error. Cancelled operations and source errors must not be
treated as successful encodes.

The pipeline validates current complete analysis, snapshots settings, reads
one source, applies source-depth linear exposure, converts to RGB24, then fits
or fills the selected 1920x1080/3840x2160 canvas. It streams frames to FFmpeg's
rawvideo stdin in exact source order. Output is CFR at the requested FPS,
YUV420P limited range with BT.709 matrix/primaries and sRGB transfer tags.
Original orientation/dimensions are normalized before video scaling; pad/crop
is explicit so frames are never stretched to a mismatched aspect ratio.

Subprocesses use argument lists with no shell, and hidden Windows creation flags.
A supervised writer feeds stdin while reader threads drain progress/stderr,
preventing pipe-buffer deadlocks. Cancellation terminates/kills the child to
unblock writes; worker cleanup waits for the active source decode if necessary.
Only a bounded number of frames and diagnostic lines are retained. Successful
rendering publishes a private sibling temporary MP4 via Windows rename into a
new path. Failure/cancellation removes temporary output; existing destinations
and original sources remain untouched. Abrupt process termination can leave a
temporary file that needs manual removal.

The GUI performs detection and rendering in QThreads, disables session-changing
controls during rendering, and reports actual encoder/fallback warnings. Video
settings are optional schema-version-1 project fields, defaulted for old projects;
loading settings does not require a configured executable to exist on this PC.

See [FFmpeg CLI documentation](https://www.ffmpeg.org/ffmpeg-all.html) and
[filter documentation](https://ffmpeg.org/ffmpeg-filters.html) for option semantics.
