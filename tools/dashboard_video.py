"""Download dashboard footage with its original sound. Skip tagged music."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from .fightedit import loudness, probe


def source(clip):
    # The scraper stores a user-facing URL too. Never execute an arbitrary
    # URL, path or yt-dlp option supplied by a dashboard or batch file.
    platform, ident = clip["p"], clip["id"]
    if platform == "ig" and re.fullmatch(r"[a-zA-Z0-9_-]{8,14}", ident):
        return f"https://www.instagram.com/reel/{ident}/"
    if platform == "yt" and re.fullmatch(r"[a-zA-Z0-9_-]{11}", ident):
        return f"https://www.youtube.com/watch?v={ident}"
    if platform == "tt" and re.fullmatch(r"[0-9]{15,21}", ident):
        handle = clip.get("by", "").lstrip("@")
        if re.fullmatch(r"[a-zA-Z0-9_.]{1,40}", handle):
            return f"https://www.tiktok.com/@{handle}/video/{ident}"
    raise ValueError("Invalid dashboard clip")


def download(clip: dict, folder: Path) -> Path:
    url = source(clip)
    key = clip["p"] + clip["id"]
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / (key + ".mp4")
    args = [
        sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist",
        "--no-progress", "--no-warnings", "--quiet", "--no-continue",
        "--socket-timeout", "20", "--retries", "2", "--extractor-retries", "1",
        "--abort-on-unavailable-fragments", "--max-filesize", "500M",
        "--match-filter", "!track & !artist & !album",
        "--format", "bv[width<=1920][height<=1920]+ba/b[width<=1920][height<=1920]/b",
        "--merge-output-format", "mp4",
        "--output", str(dest),
    ]
    if os.getenv("SSL_CERT_FILE"):
        args += ["--compat-options", "no-certifi"]
    if shutil.which("node"):
        args += ["--js-runtimes", "node"]
    if not dest.exists():
        try:
            result = subprocess.run(args + ["--", url], capture_output=True, text=True, timeout=180)
        except subprocess.TimeoutExpired as error:
            dest.unlink(missing_ok=True)
            raise ValueError("Download timed out") from error
        if result.returncode or not dest.is_file():
            dest.unlink(missing_ok=True)
            msg = result.stderr.lower()
            if "requested format is not available" in msg:
                raise ValueError("No video with clip audio available")
            if any(s in msg for s in ("log in", "login", "sign in", "private")):
                raise ValueError("Source requires sign-in")
            raise ValueError("Source unavailable or over the download limit")
    try:
        width, height, seconds, audio = probe(dest)
        if not audio or not (width and height) or seconds < 1 or loudness(dest) < -60:
            raise ValueError("Original sound missing or silent")
        if clip.get("s") and abs(clip["s"] - seconds) > max(2, clip["s"] * .05):
            raise ValueError("Download duration does not match the dashboard")
    except (ValueError, subprocess.CalledProcessError, KeyError) as error:
        dest.unlink(missing_ok=True)
        if isinstance(error, ValueError):
            raise
        raise ValueError("Incomplete or invalid audiovisual clip") from None
    return dest
