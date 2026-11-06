# AstroLapse user guide (Phases 1–4)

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

## Correct and export images

1. After analysis, leave **Enable Deflicker** on and choose a **Strength** from
   0–100%. The EV limit caps the raw correction before strength scales it.
2. Switch the right-panel **Preview** dropdown between **Original** and
   **Corrected**. The frame EV appears in the controls. The green graph curve is
   an estimate of corrected brightness; it does not include highlight clipping.
3. Inspect bright and dark frames and natural lighting transitions. Lower the
   strength or smoothing window when real lighting changes are overcorrected;
   reduce the EV limit if individual corrections are too strong.
4. Click **Export Images**. Choose a parent folder and enter a **new** output
   subfolder name. Existing folders are rejected even when empty.
5. Choose TIFF 16-bit, TIFF 8-bit or JPEG 8-bit. JPEG quality is configurable.
   TIFF 16-bit is preferable when preserving high-bit-depth inputs; converting
   an 8-bit input to 16-bit does not recover missing precision.
6. Start export and watch progress. **Cancel export** removes temporary output.
   The final folder appears only after all frames succeed. If a source is missing,
   fails decoding or changed since analysis, resolve it and analyze again;
   AstroLapse will not silently skip a frame.
7. Exported images use names such as `frame000001.tif`; `manifest.json` records
   their original source paths and EV corrections. Save the project to retain
   deflicker and output settings.

Correction currently requires untagged sRGB sources. Embedded ICC profiles,
known non-sRGB declarations and unsupported formats produce explicit errors.
Convert copies to sRGB and remove their embedded profiles before correction.
Untagged linear TIFF requires conversion too. Original previews remain available
for inspection. Original previews use cached JPEGs while corrected previews use
source data, so small compression differences can be visible.

Correction scales linear RGB channels equally and can clip bright pixels.
There is no highlight reconstruction or tone mapping. Zero strength disables
exposure change; JPEG re-encoding and bit-depth conversion can still change
exported pixels. EXIF orientation is baked into output pixels, preserving the
displayed dimensions. Metadata preservation is partial: JPEG retains normalized
EXIF where practical; TIFF retains only safe text tags from JPEG/PNG sources.
TIFF source metadata, XMP, MakerNotes and GPS preservation are not guaranteed.
Allow disk space for the full output. A forced shutdown can leave a private
`.astrolapse-export-*` folder; ordinary cancellation cleans it up.

## Render a timelapse video

1. Install FFmpeg separately and make `ffmpeg.exe` available on `PATH`, or choose
   its executable in the video dialog. It is not installed by the Python setup
   script. A build with `libx264` provides CPU H.264; H.265 needs `libx265` or an
   available hardware encoder.
2. Import and analyze the whole sequence, then inspect deflicker. Video rendering
   uses these same corrections; the Original preview toggle does not disable them.
   To render without deflicker, turn it off or set strength to zero.
3. Click **Render Video** and choose a new `.mp4` path inside an existing folder.
   An existing file is refused, so choose another name to keep both versions.
4. Select 1080p/4K and FPS. The output duration is frame count divided by FPS.
   Choose **Pad** to retain the entire image with black borders, or **Crop** to
   fill the screen by trimming edges. Neither mode stretches the image.
5. Choose H.264 for broad playback support, or H.265 when your FFmpeg build and
   intended player support it. **Detect Encoders** lists supported build capabilities;
   listing NVENC does not guarantee a working NVIDIA device/driver.
6. **Auto** attempts NVENC and falls back to CPU after an encoder failure.
   **CPU** avoids the GPU attempt; **NVENC** reports an error if it cannot run.
   Lower quality numbers request higher quality/larger files. CPU/NVENC numeric
   quality values do not represent identical compression results.
7. Start render and watch progress. Cancellation stops FFmpeg and cleans temporary
   output once the active source operation finishes. The final path appears only
   after success. Inspect the completion status for the actual encoder and warnings.
8. Save the project to retain video settings. Source images remain untouched.

Video is SDR 8-bit YUV420P. Source TIFF 16-bit is corrected at source precision
before conversion; the MP4 output retains 8-bit precision. Positive EV can clip
highlights, and chroma subsampling/lossy encoding change pixel values. MP4 color
metadata describes BT.709 primaries/matrix and sRGB transfer; playback color can
still depend on your player/display. This is not HDR or color-managed proofing.
NVENC speeds up encoding, not source decoding or brightness analysis.

Projects reference source images; they do not embed or modify them. Paths are
relative to the project location, allowing the project and images to move together.
If images move separately, restore their original locations before reopening.

During import, analysis, export or render, project-changing controls are disabled. Closing requests cancellation;
close again once the worker stops. A single large image decode cannot be interrupted.

Application logs are stored in the OS application-local-data directory under
`AstroLapse`, as `astrolapse.log`. Import warnings are also visible in the UI;
hover over the warning label for the full list.
