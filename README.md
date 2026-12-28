# AI Anime Fights

**Push to G Drive** on **Clips** or **Saved** takes the next three available clips that aren't already in the destination, cleans embedded text, flips the picture horizontally, applies a color preset based on each thumbnail and adds your caption last. It saves vertical 1080 × 1920, 30 fps H.264 MP4s. The picture sits over a blurred background. The default caption is **makeanime.app** in one straight white line with a black outline, centered 48 pixels above the picture when there is enough room, or near the top for full-height video. The edit keeps the original voices and sound effects at 100% and mixes your background track at 60% after matching loudness.

## Run with Google Drive for desktop

Use Python 3.10 or later, FFmpeg with ffprobe, libx264 and the delogo filter, and Tesseract OCR with English data. On macOS, use `brew install ffmpeg tesseract`. On Ubuntu, use `sudo apt install ffmpeg tesseract-ocr tesseract-ocr-eng`. On Windows, make sure `ffmpeg`, `ffprobe` and `tesseract` are on PATH. Node.js 22 or later helps with YouTube sources. From the extracted project folder, install the dependencies once.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

On Windows, use `py -m venv .venv` and activate with `.venv\Scripts\Activate.ps1` in PowerShell.

In your synced Google Drive folder, locate **AI Anime Fight Edits / 2 - Finished edits**. Substitute the full local folder path in the command below. On a Mac you can drag a folder from Finder into Terminal to insert its path.

```sh
python -m tools.batch --serve --drive-dir "/path/to/AI Anime Fight Edits/2 - Finished edits"
```

1. Use **Clips** to filter and sort, or **Saved** to limit the batch to your saved clips. Choose footage you have permission to edit.
2. Click **Push to G Drive**. It uses the fixed **makeanime.app** preset every time, even if you changed the custom preview. It prefers your private `.batch/background.mp3` or the track supplied at startup. If neither is available, it uses the selected browser song or asks you to choose one. A quick push never starts without music.
3. Watch progress above the clips. Keep the terminal running. You can close the browser after the job starts. Google Drive for desktop handles syncing. Check its sync status for cloud confirmation.
4. Click again for the next three. The app skips existing filenames in the destination. It reports the actual count if your filters leave fewer than three usable clips.

On the hosted dashboard, **Push to G Drive** opens the setup panel. With the local server running, choose **Open local dashboard with these clips** and press **Push to G Drive** there. This transfers the ordered clip IDs to the local tab. It never starts an upload just by opening a link. Use the local dashboard directly for one-click batches.

For a custom batch, use **Auto edit → Send 3 to Drive**. Here you can choose your own captions, song and **Saved only** filter. An interrupted upload resumes with the same preset and order. Use the original button to finish it.

The button runs one batch per click. To run straight from the terminal, omit `--serve`. Without a settings file the command reads `data/clips.json` in Trending order and uses **makeanime.app**. For the same music on every run, keep a private track at `.batch/background.mp3`, pass `--song /path/to/track.mp3` or set `FIGHT_BACKGROUND_SONG`. For custom batches, a selection in the browser takes priority. With no track configured, custom and command-line batches keep only the original audio. The song starts at its strongest section, loops for longer clips, and fades out at the end.

## Use your saved captions on another computer

The dashboard stores captions and saved clips in each browser for each site address. On the updated site, **Save batch settings** exports the filtered clip order and your current caption settings. It leaves songs and credentials out. Use the downloaded file with either Drive option.

```sh
python -m tools.batch --settings drive-batch.json --song /path/to/track.mp3 --drive-dir "/path/to/AI Anime Fight Edits/2 - Finished edits"
```

The static site can export settings and send a clip selection to the local dashboard. The local Python process performs downloads, rendering and Drive writes. Keep the dashboard data and thumbnails up to date by pulling changes from the source repository. A settings file only selects IDs found in the local dashboard.

## Upload directly with the Drive API

This option also works on a machine without Drive for desktop. Set the ID at the end of the destination folder URL. For first use, enable the Drive API in your Google Cloud project and create an OAuth desktop client. Store the client JSON outside this repository.

```sh
export DRIVE_FOLDER_ID="your-folder-id"
export DRIVE_CLIENT_SECRET_FILE="$HOME/.config/ai-anime-fights/client_secret.json"
python -m tools.batch --serve
```

Sign in to the account that owns the destination. The desktop consent flow requests full Drive access because the existing destination folder was created outside this app. The app uses the selected folder. It saves a refreshable token in `~/.config/ai-anime-fights/drive-token.json`. You can instead set `DRIVE_TOKEN_FILE` to an authorized-user JSON file or use a short-lived `DRIVE_ACCESS_TOKEN`. Keep credentials private. The uploader verifies the parent folder, filename, size and SHA-256 checksum when available.

## Embedded text

Drive batches and local test renders check the original MP4 before mirroring it or creating the blurred background. For the two reviewed clips with fixed overlays, the renderer trims the upper and lower text bands or fills the two corner labels using surrounding pixels. Other clips are sampled locally with Tesseract up to twice a second, with a limit of 120 frames. The renderer fills the areas around detected text during the matching time range. No frames are sent to an OCR service.

Check the exports for small, fast, stylized or non-English text that OCR can miss. Detailed backgrounds can look softer where letters were filled in. The in-browser preview and browser-only exports do not run the Python cleanup step.

## Batch behavior

- Use `python -m tools.batch --serve --render-only ./edits` for a local test without Drive.
- The downloader requests both picture and original audio. It skips tagged songs, unavailable clips and sources with missing or silent sound. Use footage with original dialogue and sound effects. The batch checks each export for audible audio before saving it. If fewer than three clips qualify, the app reports the count and the command exits with status 1.
- **Take turns** picks text by the original dashboard index, matching Auto edit. The FFmpeg color filters approximate the browser preview. Horizontal flip is always on in a Drive batch.
- Each output is named `fight-<platform><clip-id>.mp4`. Keeping those names in the destination prevents repeated uploads. A stopped upload resumes on the next run with the previous clip order and captions. Keep the hidden `.batch` folder until it finishes. Selected tracks are cached privately under `.batch/songs` and excluded from Git. Delete that cache when you no longer need those songs. Run one copy of the project per destination at a time.
- No recurring job is installed. The included tests run with `python -m unittest discover -s tests -v` and use no Drive account.
- Dela Gothic One is included under the SIL Open Font License in `tools/fonts/OFL.txt`.
