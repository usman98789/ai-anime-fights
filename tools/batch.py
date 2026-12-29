"""Take the next three eligible dashboard clips through Auto edit and publish to Instagram."""
import argparse
import filecmp
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

from filelock import FileLock, Timeout

from .cleanup import source_cleanup
from .dashboard_video import download, source
from .post_bridge import HANDLE, PostBridge, PostBridgeError, read_key
from .fightedit import MUSIC_VOLUME, loudness, probe, render

ROOT = Path(__file__).resolve().parents[1]
COUNT = 3
DEFAULT_LINES = ["makeanime.app"]
SONG_LIMIT = 25 * 1024 * 1024


def cache_song(data, directory):
    """Store a private, local audio file by content. Never accept a browser path."""
    if not 0 < len(data) <= SONG_LIMIT:
        raise ValueError("Use a non-empty background track up to 25 MiB.")
    digest = hashlib.sha256(data).hexdigest()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    dest = directory / digest
    if not dest.exists():
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as f:
            temp = Path(f.name)
            f.write(data)
        try:
            # Only local, self-contained formats. Reject playlists and non-audio inputs.
            result = subprocess.run([
                "ffprobe", "-v", "error", "-protocol_whitelist", "file",
                "-format_whitelist", "mp3,wav,flac,ogg,aac,mov,matroska",
                "-select_streams", "a:0", "-show_entries", "stream=codec_type:format=duration",
                "-of", "json", str(temp)
            ], capture_output=True, text=True, timeout=10)
            if result.returncode:
                raise ValueError("Unsupported music file. Choose a local MP3.")
            info = json.loads(result.stdout)
            if not info.get("streams") or not 0 < float(info["format"].get("duration", 0)) <= 1800:
                raise ValueError("Choose an audio track up to 30 minutes long.")
            if loudness(temp) < -60:
                raise ValueError("The background track is silent.")
            temp.replace(dest)
        finally:
            temp.unlink(missing_ok=True)
    return digest


def resolve_song(settings, directory):
    digest = settings.get("songId")
    if digest is None:
        return None
    if not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("Invalid music identifier.")
    path = directory / digest
    if not path.is_file() or path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError("Missing background track. Select it again.")
    return path


def clip_key(clip):
    return clip["p"] + clip["id"]


def queue(clips, settings):
    """Keep browser order and hidden filters when supplied. Otherwise use Trending."""
    lookup = {clip_key(c): (i, c) for i, c in enumerate(clips)}
    if "keys" in settings:
        keys = settings["keys"]
        if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
            raise ValueError("Invalid dashboard selection.")
        return [lookup[k] for k in dict.fromkeys(keys) if k in lookup]
    now = time.time()

    def trending(item):
        clip = item[1]
        return (clip.get("v") or 0) / max(1, (now - (clip.get("a") or 0)) / 86400)

    return sorted(lookup.values(), key=trending, reverse=True)


def caption_for(settings, index):
    # Match AutoEdit.preset's per-clip rotation, even after a filter or a skip.
    lines = settings.get("texts", DEFAULT_LINES)
    choice = settings.get("text", "rotate")
    if not isinstance(lines, list) or not all(isinstance(line, str) for line in lines):
        raise ValueError("Invalid Auto edit texts.")
    if not isinstance(choice, str):
        raise ValueError("Invalid Auto edit text selection.")
    lines = [line for line in lines if line.strip()]
    if choice == "none" or not lines:
        return ""
    if choice == "rotate":
        if lines == ["Wait for it", "Who wins this?", "Final round"]:
            return DEFAULT_LINES[0]
        return lines[index % len(lines)]
    return choice if choice in lines else lines[0]


class Directory:
    """Render to a local folder without publishing."""
    publishes = False

    def __init__(self, path):
        self.path = Path(path).expanduser().resolve()
        self.destination_id = str(self.path)
        if not self.path.is_dir():
            raise ValueError("Choose an existing destination folder.")

    def names(self):
        return {f.name for f in self.path.iterdir() if f.is_file()}

    def upload(self, path):
        target = self.path / path.name
        if target.exists():
            if filecmp.cmp(path, target, shallow=False):
                return str(target)
            raise FileExistsError(f"{path.name} already exists")
        with tempfile.NamedTemporaryFile(dir=self.path, suffix=".part", delete=False) as f:
            temp = Path(f.name)
        try:
            shutil.copyfile(path, temp)
            if temp.stat().st_size != path.stat().st_size:
                raise OSError(f"Incomplete copy of {path.name}")
            temp.rename(target)
        finally:
            temp.unlink(missing_ok=True)
        return str(target)


def produce(clip, index, settings, work, report):
    key = clip_key(clip)
    line = caption_for(settings, index)
    target = work / ("fight-" + key + ".mp4")
    report(f"Downloading {key}")
    original = download(clip, work / "source")
    temp = target.with_suffix(".part.mp4")
    report(f"Checking {key} for embedded text")
    cleanup = source_cleanup(original, key)
    report(f"Editing {key}" + (" · cleaning embedded text" if cleanup else ""))
    song = resolve_song(settings, work.parent / "songs")
    result = render(original, temp, flip=True, silent=False, song=song, musicvol=MUSIC_VOLUME, clipvol=100, text=line,
                    thumbnail=ROOT / "t" / (key + ".webp"), n=index, cleanup=cleanup)
    w, h, seconds, audio = probe(temp)
    if ((w, h) != (1080, 1920) or not audio or abs(seconds - result["dur"]) > .15
            or loudness(temp) < -60):
        raise ValueError("Incomplete edit")
    temp.replace(target)
    original.unlink()
    report(f"{key} · {result['look']} · {line or 'No text'} · {seconds:.1f}s")
    return target


def work_directory(destination, work_root):
    return work_root / hashlib.sha256(destination.destination_id.encode()).hexdigest()[:16]


def pending_publication(destination, *, work_root=ROOT / ".batch"):
    """Expose only the identity and progress of a stopped publication."""
    if not destination.publishes:
        return None
    try:
        data = (work_directory(destination, work_root) / "pending.json").read_bytes()
    except FileNotFoundError:
        return None
    state = json.loads(data)
    remaining = state["remaining"]
    return {"id": hashlib.sha256(data).hexdigest(), "next": clip_key(remaining[0][1]),
            "count": min(len(remaining), COUNT - len(state["saved"]))}


def run_batch(destination, settings, report=print, *, work_root=ROOT / ".batch"):
    work = work_directory(destination, work_root)
    work.mkdir(exist_ok=True, parents=True)
    try:
        with FileLock(work / "run.lock", timeout=0):
            return _run(destination, settings, report, work)
    except Timeout as error:
        raise RuntimeError("A batch is already running for this destination.") from error


def _run(destination, settings, report, work):
    journal = work / "pending.json"
    if not isinstance(settings, dict):
        raise ValueError("Expected a dashboard settings object.")
    if destination.publishes:
        # Check again under the lock in case another tab finished or advanced
        # the old queue between displaying the prompt and the confirmation.
        active = pending_publication(destination, work_root=work.parent)
        if (active and active["id"]) != settings.get("resumeId"):
            raise PostBridgeError("Batch changed. Check the dashboard and confirm the current selection.")
    existing = destination.names()
    completed_label = "Published" if destination.publishes else "Saved"
    action = "Publishing" if destination.publishes else "Saving"
    if journal.exists():
        state = json.loads(journal.read_text(encoding="utf-8"))
        # Do not let one dashboard button silently finish a different preset.
        previous = state["settings"].get("preset")
        if not destination.publishes and previous != settings.get("preset"):
            button = "the Clips or Saved button" if previous == "makeanime" else "Auto edit"
            report(f"Resume the interrupted batch using {button} before starting another preset.")
            return []
        report("Resuming the previous batch with its saved order and texts.")
        settings = state["settings"]
        candidates = state["remaining"]
        sent = state["saved"]
        for name in sent:
            report(f"{completed_label} {name}")
    else:
        caption_for(settings, 0)
        clips = json.loads((ROOT / "data" / "clips.json").read_text(encoding="utf-8"))
        candidates = queue(clips, settings)
        if not candidates:
            raise ValueError("No matching clips. Check the dashboard filters and refresh the list.")
        sent = []

    song = resolve_song(settings, work.parent / "songs")
    if destination.publishes and not song:
        raise PostBridgeError("Choose a background track before publishing.")
    for pos, (index, clip) in enumerate(candidates):
        if len(sent) >= COUNT:
            break
        key = clip_key(clip)
        name = f"fight-{key}.mp4"
        # The first item in a saved journal was fully rendered. The destination may
        # have accepted it just before the connection dropped. Verify again.
        resume = pos == 0 and journal.exists()
        if not resume and name in existing:
            continue
        try:
            source(clip)
            path = work / name
            if not resume or not path.is_file():
                path = produce(clip, index, settings, work, report)
        except (ValueError, subprocess.CalledProcessError) as error:
            if resume:
                raise
            reason = str(error) if isinstance(error, ValueError) else "Could not decode or render this clip"
            report(f"Skipping {key} · {reason}")
            continue

        # Save the original candidate snapshot so a new trending order or
        # daily dashboard refresh cannot expand an interrupted three-clip run.
        pending = journal.with_suffix(".tmp")
        pending.write_text(json.dumps({"settings": settings, "remaining": candidates[pos:],
                                       "saved": sent}), encoding="utf-8")
        pending.replace(journal)
        report(f"{action} {len(sent)+1} of {COUNT} · {name}")
        receipt = destination.upload(path)
        sent.append(name)
        report(f"{completed_label} {name} · {receipt}")
    # Keep local renders until every upload has been acknowledged.
    journal.unlink(missing_ok=True)
    for completed in work.glob("fight-*.mp4"):
        completed.unlink()
    report(f"Finished {len(sent)} of {COUNT} edits.")
    return sent


def options():
    parser = argparse.ArgumentParser(description=__doc__)
    dest = parser.add_mutually_exclusive_group()
    dest.add_argument("--check", action="store_true", help="Verify the Instagram connection without posting")
    dest.add_argument("--publish", action="store_true", help=f"Publish now to Instagram @{HANDLE}")
    dest.add_argument("--resume", action="store_true", help="Continue the previous Instagram publication")
    dest.add_argument("--render-only", type=Path, help="Write MP4s locally without uploading")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--settings", type=Path, help="Use an instagram-batch.json saved by Auto edit")
    action.add_argument("--serve", action="store_true", help="Open the local dashboard to run batches")
    parser.add_argument("--song", type=Path, default=os.getenv("FIGHT_BACKGROUND_SONG"),
                        help=f"Private background audio file, mixed at {MUSIC_VOLUME}%% after level matching")
    args = parser.parse_args()
    if args.serve and (args.check or args.publish or args.resume):
        parser.error("Choose --serve alone for the interactive Instagram dashboard.")
    if (args.check or args.resume) and args.settings:
        parser.error("--settings requires --publish or --render-only.")
    if not (args.serve or args.render_only or args.check or args.publish or args.resume):
        parser.error("Choose --serve, --check, --render-only DIR or --publish.")
    return args


def main():
    args = options()
    if args.render_only:
        os.environ.pop("POST_BRIDGE_API_KEY", None)
        args.render_only.mkdir(parents=True, exist_ok=True)
        destination = Directory(args.render_only)
    else:
        destination = PostBridge(read_key(), ROOT / ".batch" / "instagram" / HANDLE)
        print(f"Post Bridge verified Instagram @{HANDLE}.", flush=True)
        if args.check:
            return 0
    if not importlib.util.find_spec("yt_dlp"):
        raise RuntimeError("Install the project dependencies from requirements.txt.")
    if not all(shutil.which(cmd) for cmd in ("ffprobe", "ffmpeg")):
        raise RuntimeError("Install FFmpeg including ffprobe.")
    if not shutil.which("tesseract"):
        raise RuntimeError("Install Tesseract OCR with English data for text cleanup.")
    langs = subprocess.check_output(["tesseract", "--list-langs"], text=True).splitlines()
    if "eng" not in langs:
        raise RuntimeError("Install the English language data for Tesseract OCR.")
    if args.resume:
        active = pending_publication(destination)
        if not active:
            raise PostBridgeError("No interrupted Instagram batch to resume.")
        return 0 if len(run_batch(destination, {"resumeId": active["id"]})) == COUNT else 1
    if args.publish and pending_publication(destination):
        raise PostBridgeError("An Instagram batch was interrupted. Use --resume to continue the original selection.")
    song = args.song or (ROOT / ".batch" / "background.mp3")
    song_id = None
    if args.song or song.is_file():
        with song.expanduser().open("rb") as f:
            song_id = cache_song(f.read(SONG_LIMIT + 1), ROOT / ".batch" / "songs")
    if args.serve:
        from .dashboard_server import serve
        serve(destination, local=bool(args.render_only), song_id=song_id)
        return 0
    settings = {}
    if args.settings:
        selected = json.loads(args.settings.read_text(encoding="utf-8"))
        if not isinstance(selected, dict) or not selected.get("keys"):
            raise ValueError("Expected exported dashboard settings with selected clips.")
        settings = {key: selected[key] for key in ("keys", "texts", "text") if key in selected}
    if song_id:
        settings["songId"] = song_id
    if args.publish and not settings.get("songId"):
        raise ValueError("Choose --song or place the background track at .batch/background.mp3.")
    sent = run_batch(destination, settings, report=lambda msg: print(msg, flush=True))
    return 0 if len(sent) == COUNT else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        print(f"Batch stopped. {error}", file=sys.stderr)
        sys.exit(1)
