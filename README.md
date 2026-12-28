# AI Anime Fights

**Auto edit → Send 3 to Drive** takes three available clips from the dashboard, applies the color preset selected from each thumbnail, flips the picture horizontally and adds your caption after the flip. It saves vertical 1080 × 1920, 30 fps H.264 MP4s. The original framing stays visible over a blurred background. The default caption is **makeanime.app** in lowercase. The edit keeps the original voices and sound effects at 100% and mixes your background track at 40% after matching loudness.

## Run with Google Drive for desktop

Use Python 3.10 or later and FFmpeg with ffprobe and libx264. Node.js 22 or later helps with YouTube sources. From the extracted project folder, install the dependencies once.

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

1. In **Clips**, set filters or save specific clips. Choose footage you have permission to edit.
2. Open **Auto edit**. Use **Edit captions** to enter your lines, then choose one or select **Take turns**. Check **Saved only** to restrict the batch to saved clips that match your filters.
3. Choose **Add music** and select a local MP3 up to 25 MiB. Confirm the track under **Background music**. It stays on this computer.
4. Click **Send 3 to Drive**. Leave the terminal running. The browser tab can close. Google Drive for desktop handles syncing. Check its sync status for cloud confirmation.

The button runs one batch per click. To run straight from the terminal, omit `--serve`. Without a settings file the command reads `data/clips.json` in Trending order and uses **makeanime.app**. For the same music on every run, keep a private track at `.batch/background.mp3`, pass `--song /path/to/track.mp3` or set `FIGHT_BACKGROUND_SONG`. A selection in the browser takes priority. With no track configured, the clips keep their original audio. The song starts at its strongest section, loops for longer clips, and fades out at the end.

## Use your saved captions on another computer

The dashboard stores captions and saved clips in each browser for each site address. On the updated site, **Save batch settings** exports the filtered clip order and your current caption settings. It leaves songs and credentials out. Use the downloaded file with either Drive option.

```sh
python -m tools.batch --settings drive-batch.json --song /path/to/track.mp3 --drive-dir "/path/to/AI Anime Fight Edits/2 - Finished edits"
```

The static site can export settings. The local Python process performs downloads, rendering and Drive writes. Keep the dashboard data and thumbnails up to date by pulling changes from the source repository. A settings file only selects IDs found in the local dashboard.

## Upload directly with the Drive API

This option also works on a machine without Drive for desktop. Set the ID at the end of the destination folder URL. For first use, enable the Drive API in your Google Cloud project and create an OAuth desktop client. Store the client JSON outside this repository.

```sh
export DRIVE_FOLDER_ID="your-folder-id"
export DRIVE_CLIENT_SECRET_FILE="$HOME/.config/ai-anime-fights/client_secret.json"
python -m tools.batch --serve
```

Sign in to the account that owns the destination. The desktop consent flow requests full Drive access because the existing destination folder was created outside this app. The app uses the selected folder. It saves a refreshable token in `~/.config/ai-anime-fights/drive-token.json`. You can instead set `DRIVE_TOKEN_FILE` to an authorized-user JSON file or use a short-lived `DRIVE_ACCESS_TOKEN`. Keep credentials private. The uploader verifies the parent folder, filename, size and SHA-256 checksum when available.

## Batch behavior

- Use `python -m tools.batch --serve --render-only ./edits` for a local test without Drive.
- The downloader requests both picture and original audio. It skips tagged songs, unavailable clips and sources with missing or silent sound. Use footage with original dialogue and sound effects. The batch checks each export for audible audio before saving it. If fewer than three clips qualify, the app reports the count and the command exits with status 1.
- **Take turns** picks text by the original dashboard index, matching Auto edit. The FFmpeg color filters approximate the browser preview. Horizontal flip is always on in a Drive batch. Text already embedded in the source flips too.
- Each output is named `fight-<platform><clip-id>.mp4`. Keeping those names in the destination prevents repeated uploads. A stopped upload resumes on the next run with the previous clip order and captions. Keep the hidden `.batch` folder until it finishes. Selected tracks are cached privately under `.batch/songs` and excluded from Git. Delete that cache when you no longer need those songs. Run one copy of the project per destination at a time.
- No recurring job is installed. The included tests run with `python -m unittest discover -s tests -v` and use no Drive account.
- Dela Gothic One is included under the SIL Open Font License in `tools/fonts/OFL.txt`.
