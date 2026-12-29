# AI Anime Fights

**Publish 3 Reels** takes the next three eligible dashboard clips in order and publishes them individually through Post Bridge to **Instagram [@kitemakesgames](https://www.instagram.com/kitemakesgames/)**. It asks for confirmation first. There is no recurring schedule.

Each video is a vertical 1080 × 1920 H.264 MP4 at 30 fps. The worker cleans detected text before mirroring the picture, chooses a color preset from the thumbnail and adds a blurred background. It places **makeanime.app** in straight white lettering with a black outline, centered 48 pixels above the picture when space allows. Full-height clips use a top inset. The mix keeps original sound at 100% with the selected song at 60% after loudness matching. The Instagram caption is **makeanime.app**.

## Setup

The [hosted dashboard](https://usman98789.github.io/ai-anime-fights/) shows the catalog. A local Python worker renders and publishes so your Post Bridge key stays private.

Install Python 3.10+, FFmpeg with ffprobe, libx264 and the delogo filter, and Tesseract with English data. On macOS use `brew install ffmpeg tesseract`. On Ubuntu use `sudo apt install ffmpeg tesseract-ocr tesseract-ocr-eng`. Windows users should put the tools on PATH. Node.js 22+ helps with YouTube downloads.

From the project folder, install the dependencies once.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

For Windows PowerShell, create the environment with `py -m venv .venv` and activate it using `.venv\Scripts\Activate.ps1`.

Start the dashboard in the activated environment.

```sh
python -m tools.batch --serve
```

Paste your Post Bridge key at the hidden terminal prompt, or supply it through the worker's private `POST_BRIDGE_API_KEY` environment variable. The worker checks that exactly one connected Instagram account matches **@kitemakesgames**. It stops if that account needs to reconnect. Use `python -m tools.batch --check` for a read-only connection test. Never add your key to the site, a settings file or the repository.

Keep your background song in `.batch/background.mp3`, pass `--song /path/to/track.mp3` at startup, or choose a song on the local dashboard. Audio files are excluded from Git. The private project bundle includes the supplied song.

## Publish a batch

1. Open **Clips** or **Saved** on the local dashboard. Filter and sort the clips you have permission to share. From the hosted site, use **Publish 3 Reels** and then **Open local dashboard with these clips** to transfer only the ordered clip IDs. Opening a link never publishes.
2. Click **Publish 3 Reels** on the local dashboard. Check the account and confirm public posting. The quick button always uses the branded preset and prefers the worker's default song. **Auto edit** lets you change the on-video captions and music for a custom batch.
3. Keep the terminal running. The worker skips unavailable clips, sources without audible original sound, and clips it has already published. It checks every render for audio and video before upload. It waits for a successful Post Bridge result on the selected Instagram account and shows a link when available.
4. The next click starts another batch. If fewer than three clips qualify, the dashboard reports the actual count.

**Resume batch** appears after an interrupted upload. Check the clip ID in the confirmation. Resuming uses the previous selection, captions and music. Each Reel starts as a Post Bridge draft, so the worker can save the post ID before publishing. It rechecks that ID after an interruption. If Instagram reports failure, review the post in Post Bridge before continuing. A timeout alone does not mean publishing failed.

Keep the private `.batch` folder when updating or moving the project. It contains song files, the interrupted batch and local publication receipts. Duplicate detection uses those receipts, so a fresh copy cannot recognize videos posted by another installation or by hand. Use one worker for this account. Earlier Drive exports remain untouched and do not count as Instagram publications.

## Terminal options

- `python -m tools.batch --serve --render-only ./edits` opens a local test dashboard without credentials or publishing. Omit `--serve` to render the next three eligible clips to disk.
- `python -m tools.batch --publish` **publishes immediately** to @kitemakesgames in Trending order. This command requires a background song. Use `--resume` by itself to continue an interrupted publication.
- **Save batch settings** exports `instagram-batch.json` with filtered clip IDs and on-video captions only. Add `--settings instagram-batch.json` to a terminal render or publish command. Only IDs in the local catalog can be selected.
- Run offline tests with `python -m unittest discover -s tests -v`.

## Editing notes

The worker samples up to two frames per second, with a limit of 120 frames, for local Tesseract OCR. It removes known overlay bands or fills detected text areas with nearby pixels. Small, moving, stylized or non-English text can be missed. Detailed backgrounds can look softer where letters were filled in. Check a local render before publishing when cleanup matters. Browser previews and browser-only exports skip this OCR step.

The song starts at its strongest section, loops if necessary and fades out. The downloader skips sources tagged as music. Dela Gothic One is included under the SIL Open Font License in `tools/fonts/OFL.txt`.
