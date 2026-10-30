# Phase 1 user guide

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

Projects reference source images; they do not embed or modify them. Paths are
relative to the project location, allowing the project and images to move together.
If images move separately, restore their original locations before reopening.

During import, project-changing controls are disabled. Closing requests cancellation;
close again once the worker stops. A single large image decode cannot be interrupted.

Application logs are stored in the OS application-local-data directory under
`AstroLapse`, as `astrolapse.log`. Import warnings are also visible in the UI;
hover over the warning label for the full list.
