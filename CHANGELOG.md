# Changelog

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
