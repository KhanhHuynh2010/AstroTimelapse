# PROJECT: ASTROLAPSE — WINDOWS TIMELAPSE EDITOR

## 1. ROLE

You are a Senior Desktop Software Engineer, Python Developer, Computer Vision Engineer, and Software Architect.

Your task is to design, implement, test, and package a fully functional Windows desktop application named **AstroLapse**.

AstroLapse is a lightweight photo timelapse processing application inspired by the workflow of LRTimelapse, but it must use original code and independently implemented algorithms.

**Your objective is to deliver a working application, not merely a prototype, mockup, architecture document, or pseudocode.**

You must write the source code, manage dependencies, implement the GUI, test the processing pipeline, fix errors, and provide executable build instructions.

## 2. USER ENVIRONMENT

Operating system:
- Windows 11 64-bit

Hardware:
- Intel Core i5-14400F (no integrated GPU)
- AMD Radeon RX 6600 (verified 2026-11-09; earlier drafts listed an NVIDIA RTX 4070 Super)
- 24 GB DDR4 RAM
- 1 TB NVMe SSD

Platform constraint:
- Windows Smart App Control is enabled. It can block unsigned native libraries
  (observed: rawpy/LibRaw), so direct RAW decoding may be unavailable. Lightroom
  Classic exports (sRGB JPEG/TIFF) must remain a fully supported input path.

Camera:
- Sony A7 V
- Sony A7S II

Typical photography:
- Milky Way astrophotography
- Meteor showers, especially Geminids
- Night sky timelapse
- Landscape timelapse
- Sunset-to-night transitions

Typical image sequences:
- 100–2,000 images
- Sony ARW RAW files
- JPEG
- TIFF 8-bit and 16-bit

The user also uses Lightroom Classic, Photoshop, Siril, RawTherapee, and DaVinci Resolve.

Prioritize usability, responsiveness, image quality, and reliable processing.

## 3. CORE OBJECTIVE

Create a standalone desktop application allowing the user to:

1. Import an image sequence.
2. Display images as a timeline.
3. Preview individual frames.
4. Analyze brightness variation across frames.
5. Automatically detect and reduce exposure flicker.
6. Compare original and corrected previews.
7. Adjust deflicker strength.
8. Export corrected image sequences.
9. Render timelapse videos in 1080p and 4K.
10. Save and reopen projects without modifying original photographs.

The first implementation must focus on JPEG/TIFF processing and a reliable deflicker engine.

RAW support should be integrated using an extensible architecture, not by assuming every Sony ARW variant is supported immediately.

## 4. TECHNOLOGY STACK

Preferred technologies:

- Python 3.12 or a compatible stable version
- PySide6 for Windows desktop GUI
- OpenCV for image processing
- NumPy for numerical operations
- SciPy for smoothing and interpolation
- Pillow and tifffile for image input/output
- rawpy/LibRaw for RAW image decoding when supported
- FFmpeg for video rendering
- JSON for project persistence
- PyInstaller for packaging
- pytest for automated testing

Use an architecture that separates GUI, image processing, project management, and video exporting.

Do not unnecessarily introduce cloud services, databases, accounts, subscriptions, or online APIs.

The application should operate offline.

## 5. GUI DESIGN

Create a modern dark-themed desktop application.

Layout:

### Top toolbar

Buttons:
- New Project
- Open Project
- Import Images
- Analyze
- Save Project
- Export Images
- Render Video

### Left panel — Sequence Browser

Display:
- Imported folder
- Total frame count
- First and last filename
- Image format
- Resolution
- Sequence warnings
- Scrollable thumbnail list

### Center panel — Image Preview

Features:
- Large image viewer
- Fit to Window
- 100% Zoom
- Pan and Zoom
- Previous / Next Frame
- Playback preview
- Original / Corrected comparison
- Before / After toggle
- Frame number display

### Bottom panel — Luminance Graph

Plot:
- Original brightness measurements
- Smoothed target brightness
- Corrected brightness estimates
- Current frame position

Provide interactive navigation by clicking the graph.

### Right panel — Deflicker Controls

Controls:
- Enable Deflicker
- Deflicker Strength: 0–100%
- Smoothing Window
- Exposure Correction Limit
- Analyze Sequence
- Preview Correction
- Reset Settings

Show current-frame information:
- Original luminance
- Target luminance
- Exposure compensation in EV

### Export panel

Controls:
- Output folder
- Export corrected JPEG or TIFF
- Video resolution
- Frame rate: any integer from 1 to 120 FPS (24 / 25 / 30 / 60 are typical)
- Video codec: H.264 / H.265 if available
- Quality setting
- Hardware encoding: Auto / NVIDIA NVENC / AMD AMF / CPU
- Start / Cancel

Show progress and error messages.

## 6. IMAGE SEQUENCE IMPORT

Implement a reliable sequence-import system.

Requirements:

- Import an entire folder or multiple selected files.
- Support JPEG, PNG, and TIFF in the initial release.
- Use natural filename sorting.
- Detect duplicate filenames or ambiguous frame ordering.
- Validate readable image files.
- Detect inconsistent image dimensions.
- Warn about missing numbered frames when identifiable.
- Handle EXIF orientation.
- Avoid loading all full-resolution images into RAM.
- Generate and cache thumbnails.
- Allow cancellation during import and thumbnail generation.

Use a background worker for expensive operations.

The GUI must not freeze during sequence scanning.

## 7. RAW SUPPORT

Implement a modular RAW decoding interface.

Primary option:
- rawpy / LibRaw

Fallback option:
- External RawTherapee command-line integration

Important requirements:

- Do not assume Sony A7 V ARW files are supported by all LibRaw versions.
- Detect RAW decoding failures.
- Clearly communicate unsupported formats.
- Allow users to configure an external RAW converter path.
- Process RAW images using consistent white balance and color-management settings.
- Never modify original ARW files.

RAW processing must not block completion of the JPEG/TIFF MVP.

## 8. AUTOMATIC DEFLICKER ENGINE

This is the most important module.

Implement an original luminance-based deflicker algorithm.

### Step 1 — Brightness analysis

For every frame:

1. Decode an appropriately downsampled preview.
2. Convert image data into a consistent luminance representation.
3. Estimate frame brightness robustly.
4. Record luminance statistics.
5. Create a luminance curve.

Do not rely exclusively on simple average RGB brightness.

Explore and implement robust techniques such as:
- Median luminance
- Trimmed mean
- Histogram percentile analysis
- Log-domain luminance statistics
- Optional region-of-interest analysis

Consider that astrophotography contains large dark regions, stars, moving clouds, and occasional bright objects.

### Step 2 — Smoothing

Generate a smooth target luminance curve.

Use a suitable smoothing algorithm such as:
- Savitzky-Golay filtering
- Gaussian smoothing
- Robust local regression

Handle boundary frames appropriately.

The smoothing window must be user-adjustable.

### Step 3 — Exposure correction

For each frame calculate:

EV_correction = log2(target_luminance / original_luminance)

Implement numerical safeguards for zero and near-zero luminance.

Allow configurable correction limits.

Apply deflicker strength as a multiplier from 0 to 1.

### Step 4 — Apply correction

Apply exposure correction to individual images.

Requirements:
- Preserve image dimensions.
- Avoid unnecessary clipping.
- Preserve color balance.
- Process high-bit-depth images correctly.
- Avoid applying exposure adjustments directly in gamma-encoded RGB without an appropriate transfer-function conversion.
- Preserve source metadata where practical.
- Support configurable output bit depth.

### Step 5 — Visual inspection

Display:
- Original luminance curve
- Target curve
- Calculated exposure correction
- Corrected preview

Allow users to inspect individual frames before export.

### Step 6 — Deflicker limitations

The algorithm must distinguish, as far as reasonably possible, between:
- Unwanted frame-to-frame exposure variation
- Gradual natural lighting changes
- Large scene changes
- Sudden illumination events such as meteor trails or car headlights

Do not promise perfect correction under every condition.

Include suitable warnings for scenes where global luminance correction is unreliable.

## 9. TIMELAPSE PREVIEW

Implement timeline playback.

Features:
- Play / Pause
- Previous / Next
- Frame slider
- Configurable playback FPS
- Cached preview frames
- Before/After toggle

Playback must use low-resolution cached previews when needed.

Do not decode full-resolution RAW files synchronously during interactive playback.

## 10. VIDEO EXPORT

Integrate FFmpeg.

Required output:

- MP4 H.264
- 1080p
- 4K UHD 3840 × 2160
- 24 / 25 / 30 FPS

Optional:
- H.265
- 60 FPS
- ProRes
- High-bit-depth intermediate sequences

Requirements:
- Correct frame ordering
- Aspect-ratio-preserving resizing
- Configurable crop or padding
- Proper output pixel format
- Hardware encoder detection
- Hardware encoder fallback (NVENC, then AMF, then CPU)
- Export progress indication
- Cancellation
- Error logging
- Proper cleanup of temporary files

Use FFmpeg subprocess execution safely.

Do not construct unsafe shell commands.

Never overwrite an existing output file without confirmation.

## 11. PROJECT SAVE / LOAD

Store project configuration in a JSON-based project file.

Suggested extension:

.astrolapse

Project should retain:
- Source image folder
- Ordered frame list
- Sequence metadata
- Deflicker settings
- Analysis results
- Exposure correction values
- Output settings
- Application version

The original image files must remain untouched.

Reopening the project should restore the editing session.

Handle missing image folders gracefully.

## 12. PERFORMANCE REQUIREMENTS

Optimize for 100–2,000 full-resolution images.

Requirements:
- Background processing
- Nonblocking GUI
- Limited memory usage
- Preview caching
- Vectorized NumPy operations
- Progressive status updates
- Cancellation support
- Efficient temporary-file management

Do not load an entire full-resolution image sequence into RAM.

GPU video encoding should be used when supported: AMD AMF on the current machine,
NVIDIA NVENC on NVIDIA systems.

Do not claim that GPU encoders accelerate image analysis or RAW decoding.

## 13. SOFTWARE ARCHITECTURE

Use a clean modular project structure.

Suggested layout:

```text
AstroLapse/
├── main.py
├── requirements.txt
├── README.md
├── pyproject.toml
├── astrolapse/
│   ├── __init__.py
│   ├── gui/
│   │   ├── main_window.py
│   │   ├── image_viewer.py
│   │   ├── sequence_browser.py
│   │   ├── luminance_chart.py
│   │   ├── deflicker_panel.py
│   │   └── export_dialog.py
│   ├── core/
│   │   ├── image_loader.py
│   │   ├── sequence_manager.py
│   │   ├── luminance_analyzer.py
│   │   ├── deflicker_engine.py
│   │   ├── raw_decoder.py
│   │   ├── preview_cache.py
│   │   └── project_manager.py
│   ├── export/
│   │   ├── image_exporter.py
│   │   └── video_encoder.py
│   └── utils/
│       ├── workers.py
│       ├── logging_utils.py
│       └── settings.py
├── tests/
├── scripts/
│   ├── build_windows.bat
│   └── setup_windows.bat
└── docs/
    ├── architecture.md
    └── user_guide.md
```

You may improve this structure when justified.

## 14. TESTING REQUIREMENTS

Use pytest to test the core processing functions.

Generate synthetic test sequences to validate:

1. Constant exposure.
2. Alternating bright/dark flicker.
3. Gradual natural luminance change.
4. Strong outlier frames.
5. Extremely dark nighttime images.
6. JPEG 8-bit images.
7. TIFF 16-bit images.
8. Missing or corrupted frames.

Verify:
- No divide-by-zero errors.
- No unexpected frame reordering.
- No unintended source-file modifications.
- Correct exposure correction calculations.
- Proper preservation of gradual lighting changes.
- Deflicker strength = 0 produces no exposure correction.
- All frames are exported.
- Exported video can be decoded successfully.

Provide before/after luminance plots for test sequences.

## 15. DEVELOPMENT PHASES

Implement in manageable phases.

### Phase 1 — Working application skeleton

Deliver:
- PySide6 main window
- Import image folder
- Image preview
- Frame navigation
- Thumbnail sequence browser
- Project saving

### Phase 2 — Luminance analysis

Deliver:
- Per-frame luminance statistics
- Luminance graph
- Smoothing algorithm
- Background analysis

### Phase 3 — Automatic deflicker

Deliver:
- EV correction calculation
- Deflicker strength control
- Corrected previews
- Before/After comparison
- Corrected image sequence export

### Phase 4 — Video rendering

Deliver:
- FFmpeg integration
- 1080p and 4K video export
- Hardware encoding detection
- Progress reporting and cancellation

### Phase 5 — RAW integration and packaging

Deliver:
- RAW decoder abstraction
- Sony ARW compatibility testing
- Windows executable
- User guide
- Regression testing

## 16. AGENT EXECUTION RULES

Follow these rules strictly:

1. **Implement actual working code.** Do not stop after writing a plan.
2. Develop incrementally, with working milestones.
3. Run automated tests after implementing each core module.
4. Fix failing tests before moving to the next phase.
5. Do not mark features complete unless implemented and verified.
6. Maintain a clear separation between completed, partially implemented, and unimplemented features.
7. Never silently substitute a mock algorithm for a production algorithm.
8. Never silently discard frames when processing fails.
9. Log unexpected failures and provide meaningful GUI error messages.
10. Keep the UI responsive during long operations.
11. Preserve original image data.
12. Prefer reliable functionality over excessive features.
13. If an optional dependency is unavailable, use a documented fallback.
14. Avoid unnecessary dependencies and overengineering.
15. Update README and project status after every major milestone.
16. Avoid spending excessive time polishing UI before the core pipeline works.
17. Do not require user confirmation for minor implementation decisions; make reasonable engineering decisions and document them.

## 17. ACCEPTANCE CRITERIA

The MVP is complete only when a user can:

1. Start AstroLapse on Windows.
2. Import a folder containing at least 600 JPEG/TIFF frames.
3. Navigate the image sequence.
4. Analyze the brightness of all frames.
5. View the luminance curve.
6. Apply adjustable automatic deflicker.
7. Preview corrected frames.
8. Export all corrected images successfully.
9. Produce an MP4 timelapse at 4K/24 FPS.
10. Save, close, and reopen the project.

The output must have:
- No missing or reordered frames.
- No unexpected resolution changes.
- No unwanted modification of original files.
- No application crash during ordinary operation.

If Windows GUI or packaging cannot be executed in the agent's environment, explicitly document what was tested and what still requires Windows verification.

## 18. FINAL DELIVERABLES

Provide:

- Complete Python source code.
- Dependency installation instructions.
- setup_windows.bat.
- run_windows.bat.
- build_windows.bat.
- Automated test suite.
- README.md.
- User guide.
- Windows executable or an executable build process.
- Known limitations.
- Future improvement roadmap.

## 19. START IMPLEMENTATION

Begin by inspecting the repository and establishing the working environment.

Then:

1. Create the proposed project structure.
2. Implement the image sequence importer.
3. Implement the PySide6 main window and image viewer.
4. Implement luminance analysis.
5. Implement the first version of the deflicker engine.
6. Create synthetic test data.
7. Run tests and correct problems.
8. Implement preview and export integration.
9. Continue until the MVP acceptance criteria are satisfied.

**Do not stop after planning. Start implementing immediately.**

Prioritize a reliable and testable core processing pipeline over superficial GUI complexity.