# Phase 1 architecture

- `core/image_loader.py`: source decoding and EXIF orientation; display-only
  unsigned TIFF conversion with tifffile/NumPy and JPEG/PNG with Pillow.
- `core/sequence_manager.py`: deterministic natural ordering, metadata, warning
  detection, cooperative cancellation and disk-backed previews/thumbnails.
- `core/project_manager.py`: version-1 JSON validation and atomic project writes.
  Saves relative source paths, ordered frames, sequence metadata, current frame
  and application version. Opening rescans metadata and warnings to reflect source changes.
- `gui/main_window.py`: desktop controls, import/preview QThreads and session state.
  Widgets and QPixmap are only touched on the GUI thread. Preview workers emit QImage.
- `gui/image_viewer.py`: aspect-ratio-preserving fit-to-window display.

Import is transactional: a complete scan replaces the current session; cancellation
or folder-level failure retains it. Failed individual frames remain in the sequence.
No source image is opened for writing. Save rejects overwriting a referenced image.
Cache keys include source path, file size, modification time and cache version.
Thumbnail generation reuses the disk preview instead of decoding source pixels twice.
Rapid navigation coalesces pending requests and never creates an unbounded work queue.

Later phases can add analysis and export modules without coupling processing to Qt.
No analysis settings or fake analysis results are introduced in this phase.
