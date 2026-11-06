# AstroLapse architecture (Phases 1–2)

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
  cursor and click navigation, without a plotting dependency.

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

Phase 3 will calculate EV corrections and add corrected previews/export using
the measured and target curves. No exposure correction is applied in Phase 2.
