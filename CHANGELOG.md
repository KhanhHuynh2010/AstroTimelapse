# Changelog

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
