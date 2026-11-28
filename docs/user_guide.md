# AstroLapse user guide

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

## RAW sequences

Install `requirements-raw.txt` into the application interpreter for rawpy/LibRaw
decoding. Before importing RAW files, open **RAW Settings** and choose a backend.
rawpy uses fixed R/G/B/G2 gains; the initial unit gains are not calibrated camera
white balance. Automatic brightness and automatic white balance are disabled.
Use gains appropriate to the whole sequence and inspect the result before export.

RawTherapee requires its CLI executable and an explicit PP3 profile. The profile
must use enabled Custom white balance with fixed Temperature/Green/Equal,
disabled Exposure Auto and HistogramMatching, disabled Crop/Resize, and built-in
RTv4_sRGB or RT_sRGB output without custom gamma. No source-sidecar profile or
automatic backend fallback is used. Real RawTherapee execution remains unverified.

Changing settings for a loaded RAW sequence rescans it in the background and
discards its analysis; cancelling the rescan retains the previous session.
Project files retain RAW settings. PP3 contents participate in cache and analysis
fingerprints; changing that file requires analysis again. Preserve the profile
and converter installation when moving a project to another computer.

RAW development returns oriented sRGB uint16 RGB for the shared processing
pipeline. Exported TIFF does not preserve RAW sensor data or RAW metadata.
An extension being recognized does not establish support for a camera model;
unsupported files remain in sequence order with explicit errors. No Sony ARW
camera compatibility has been validated by the synthetic DNG tests.

For an executable bundle, follow [Windows packaging](packaging.md) and keep the
entire generated folder together. FFmpeg remains an external dependency.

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

1. The packaged release includes FFmpeg in its `ffmpeg` folder and uses it
   automatically. When running from source, install FFmpeg separately and make
   `ffmpeg.exe` available on `PATH`, or choose its executable in the video dialog;
   it is not installed by the Python setup script. A build with `libx264` provides CPU H.264; H.265 needs `libx265` or an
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

## Video options added in the 2026-11 update

- **Resolution**: 1080p, 1440p, 4K, vertical 1080 x 1920 and 2160 x 3840, or
  the source size (the first frame's dimensions, rounded down to even
  numbers; very large frames may be refused by a GPU encoder).
- **Bit depth**: 10-bit is available with H.265 only. It reduces banding in
  dark skies; some older players and devices cannot play 10-bit HEVC. It was
  checked with AMD AMF and the CPU encoder; NVIDIA NVENC 10-bit is untested.
- **Quality**: pick a preset or type the encoder value (lower = better
  quality, larger file).
- **Crop position**: with "Fill and crop edges", choose which part of the
  picture is kept (top/left ... bottom/right) instead of the centre.
- The dialog proposes a file name that does not exist yet and shows the video
  length for the chosen frame rate. The last used choices become the defaults
  for new sequences.

## Crop the video in the viewer

Frame the video before rendering instead of guessing in the render dialog:

1. Choose a shape in the crop list under the viewer: original shape, 16:9,
   9:16, 4:3, 3:2, 1:1, 4:5, 21:9 or 2.39:1. A frame of that shape appears,
   as large as fits, with the area outside it dimmed.
2. Drag inside the frame to move it; drag a corner to resize it. The shape is
   kept. The status bar shows the crop size in source pixels.
3. Click **Done**. The viewer then shows only the cropped picture, and so does
   **Play**, so you see the video framing before rendering. **Edit crop**
   returns to editing; "No crop" removes it.

The crop is the same for every frame and is saved with the project. It is
applied to the source frame before resizing to the video resolution, so pick a
resolution of the same shape (for example 9:16 with a vertical resolution) to
avoid further cropping or black bars; the render dialog warns when the shapes
differ, and then **Aspect ratio** decides how the crop is fitted. **Source
size** renders the crop at its own pixel size. Exported images and source
files are never cropped.

## Viewer zoom

Mouse wheel zooms around the cursor, dragging pans, and a double-click (or the
Fit / 100% button) switches between fitting the frame and 100%, where one
source pixel is one screen pixel. While zoomed in, the frame is loaded at full
resolution; the zoom is kept when you move to another frame.

Shortcuts: Analyze F5, Export Images Ctrl+E, Render Video Ctrl+R, Import Music
Ctrl+M, Play/Pause Space, previous/next frame Left/Right.

## Playback and music

- Press **Play** (or Space) to preview the sequence at the video frame rate set in
  Render Video. With Preview set to Corrected, the deflicker correction is applied.
  Playback uses the cached previews (for RAW, the camera-embedded JPEG), so it shows
  timing and flicker, not final rendering quality. Late frames are skipped to stay
  in time with the music. Clicking a frame, the slider or the graph stops playback.
- **Import Music** chooses an MP3, WAV, M4A, AAC, FLAC, OGG or Opus file. It plays
  during playback and is added to rendered videos as AAC. Music longer than the
  video is cut with a 2-second fade-out; shorter music ends in silence. The bar
  under the viewer shows the video length so you can pick a matching track.
  Clear the music in the Render Video dialog. The music file is never modified.

## Speed (frame rate)

The **Speed** box next to Play sets how many photos are shown per second, from 1 to
120 FPS. Lower values make the timelapse slower and longer; the label beside the
slider shows the current time and total video length. Changes apply immediately,
even while playing, and are used by Render Video (they can also be changed there).

Export Images and Render Video analyze the sequence automatically if it has not
been analyzed yet, then open their dialog.

## Lightroom workflow (no RAW decoder needed)

Use this when AstroLapse cannot decode RAW, for example when Windows Smart App
Control blocks the optional RAW decoder (the import warnings say so).

1. In Lightroom Classic, edit the sequence and export it with **File Settings:
   TIFF, 16 bits/component, Color Space sRGB** (or JPEG, sRGB). Keep file names
   in sequence order and do not resize unless you want smaller video frames.
2. In AstroLapse, **Import Images** from the export folder, then Analyze,
   check the graph, Play, and Render Video or Export Images.

Images must be sRGB. Exports in Adobe RGB, ProPhoto RGB or Display P3 are
rejected with the profile name; export them again as sRGB.

## Music tab (soundtrack)

Open the **Music** tab under the preview after importing music:

- The waveform shows the whole song. The highlighted region is the part heard in
  the video; it is as long as the video at the current Speed.
- **Drag the region** (or click the waveform) to choose where the music starts,
  for example to skip a slow intro. Play uses the same start point.
- **Fade in / Fade out** set the fade lengths in seconds (0 turns a fade off).
  The yellow line shows the volume. Render Video applies exactly these settings.
- **Remove** deletes the music from the project (the file is not touched).

## Application icon

Put `app.ico` (recommended, with sizes 16–256 px) or a square `app.png` (512 px or
larger) in `astrolapse/resources/`, then restart AstroLapse.

