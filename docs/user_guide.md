# AstroLapse user guide (Phases 1–2)

1. Start `scripts\run_windows.bat`.
2. Click **Import Images** and choose a folder of JPEG, PNG or TIFF files.
3. Watch import progress. **Cancel import** retains the previous sequence.
4. Select a thumbnail, move the slider, click **Previous**/**Next**, or use
   the left/right arrow keys to navigate. Preview fits the window automatically.
5. Inspect warnings below sequence details. Corrupt or missing frames retain
   their position and show an unavailable-preview message.
6. Click **Save Project** (`Ctrl+S`) to write an `.astrolapse` JSON file.
7. Click **Open Project** (`Ctrl+O`) to restore the ordered sequence and frame.
   Existing cached previews are reused; missing images are reported.
8. **New Project** clears the session. Unsaved projects prompt to save/discard/cancel.

## Brightness analysis

1. Click **Analyze** after import. Analysis runs in the background with progress;
   navigation remains available. **Cancel analysis** keeps the previous result.
2. Read the graph: blue is measured brightness, gold is the smoothed target,
   and the vertical dashed line is the current frame. The vertical axis is EV
   relative to linear white (1.0 = 0 EV); values below white are negative.
3. Click the graph to select a frame. Per-frame linear brightness, target, median
   and P10/P90 appear below it. Failed frames retain their positions with gaps.
   Hover over the analysis summary to read all frame errors.
4. Adjust **Smoothing window** and finish editing (Enter or leave the field) to
   recompute the target. Even inputs round up to the next odd number. Larger
   windows smooth longer fluctuations but can remove natural lighting changes.
5. Save the project to retain measurements, target and smoothing settings.
   Opening an older project still works. Source size/mtime changes discard saved
   analysis and show a warning; click **Analyze** again.

Analysis assumes opaque sRGB RGB/grayscale images, using source samples rather
than cached display JPEGs. This also applies to TIFF: linear TIFF and other
profiles require conversion first. Embedded ICC profiles are not transformed.
Unsigned TIFF 16-bit precision is retained during measurement. Transparent,
CMYK or unsupported sample formats show explicit errors without removing frames.
Mostly black or clipped frames are flagged because measurements may be unreliable.
Clouds, scene cuts and large bright objects can still alter the global target.
This phase shows analysis only; it does not yet correct or export image pixels.

Projects reference source images; they do not embed or modify them. Paths are
relative to the project location, allowing the project and images to move together.
If images move separately, restore their original locations before reopening.

During import or analysis, project-changing controls are disabled. Closing requests cancellation;
close again once the worker stops. A single large image decode cannot be interrupted.

Application logs are stored in the OS application-local-data directory under
`AstroLapse`, as `astrolapse.log`. Import warnings are also visible in the UI;
hover over the warning label for the full list.
