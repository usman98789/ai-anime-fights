"""Claim and deliver at most one private queue slot. Run as python -m tools.schedule."""
from contextlib import contextmanager
import getpass
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
from threading import current_thread, main_thread
import time
from urllib.parse import urlsplit
import warnings

import requests

from . import batch, dashboard_video

SITE = "https://kite-reels-queue.trimraccoon128.chatgpt.site"
ENDPOINTS = {"/api/tick", "/api/upload", "/api/complete", "/api/fail"}
REVIEWED = ("igDhWVxQeBsP0", "igDhWCeUliKQR")
MAX_ATTEMPTS = 10
RENDER_SECONDS = 9 * 60


class ScheduleError(RuntimeError):
    """A short status safe to log without the provider response or credentials."""


def _prompt():
    if sys.stdin.isatty():
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                return getpass.getpass("Private scheduler token (hidden): ").strip()
            except (getpass.GetPassWarning, EOFError):
                pass
    return ""


def _no_auth(request):
    # An explicit auth callback also suppresses Requests' automatic .netrc login.
    request.headers.pop("Authorization", None)
    return request


class Client:
    def __init__(self, token=None):
        # Never pass this credential on to the browser, downloader, OCR or FFmpeg.
        env_token = os.environ.pop("KITE_SITE_TOKEN", "")
        self._token = (token or env_token).strip() or _prompt()
        if not self._token or any(c.isspace() for c in self._token):
            raise ScheduleError("A private scheduler token is required.")

    def post(self, endpoint, payload):
        if endpoint not in ENDPOINTS:
            raise ScheduleError("Unsupported queue operation.")
        try:
            response = requests.post(
                SITE + endpoint, json=payload, auth=_no_auth, allow_redirects=False,
                headers={"OAI-Sites-Authorization": "Bearer " + self._token,
                         "Content-Type": "application/json"}, timeout=(10, 90)
            )
            if not 200 <= response.status_code < 300:
                raise ScheduleError(f"Queue request failed (HTTP {response.status_code}).")
            data = response.json()
            if not isinstance(data, dict):
                raise ScheduleError("Unexpected queue response.")
            return data
        except (requests.RequestException, ValueError):
            raise ScheduleError("Queue response unavailable.") from None


def _claim(job):
    if (not isinstance(job, dict) or not job.get("id") or not isinstance(job.get("lease"), str)
            or not job["lease"]):
        raise ScheduleError("Invalid queue lease.")
    return {"id": job["id"], "lease": job["lease"]}


def _failed(client, claim):
    try:
        client.post("/api/fail", {**claim, "error": "Could not prepare or upload this Reel."})
    except Exception:
        raise ScheduleError("Could not confirm the failed slot. Check the queue.") from None
    raise ScheduleError("Could not prepare or upload this Reel.") from None


def _put(url, stream):
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.port not in (None, 443) or parsed.fragment):
        raise ScheduleError("Invalid media upload destination.")
    response = requests.put(url, data=stream, headers={"Content-Type": "video/mp4"},
                            auth=_no_auth, allow_redirects=False, timeout=(15, 240))
    if not 200 <= response.status_code < 300:
        raise ScheduleError("Media upload failed.")


def deliver(client, job, clip, path):
    """Deliver one trusted render. Never fail or resend after completion may have started."""
    claim = _claim(job)
    try:
        source = dashboard_video.source(clip)
        key = batch.clip_key(clip)
        if not isinstance(job.get("skip"), list) or key in job["skip"]:
            raise ScheduleError("Source already used.")
        if job.get("url") and batch.clip_key(dashboard_video.clip_from_url(job["url"])) != key:
            raise ScheduleError("Source differs from the requested clip.")
        path = Path(path)
        if path.suffix.lower() != ".mp4" or not path.is_file() or path.is_symlink():
            raise ScheduleError("Expected a local MP4.")
        label = " ".join(str(clip.get("t") or clip.get("by") or key).split())[:80]
        with path.open("rb") as stream:
            size = os.fstat(stream.fileno()).st_size
            if not size:
                raise ScheduleError("Empty render.")
            upload = client.post("/api/upload", {
                **claim, "key": key, "size": size, "url": source, "label": label,
            })
            media = upload.get("media_id")
            if not isinstance(media, str) or not media.strip():
                raise ScheduleError("No media ID.")
            _put(upload["upload_url"], stream)
    except (Exception, KeyboardInterrupt):
        _failed(client, claim)

    # The service may already have submitted the post when a response is lost.
    # Only the service can reconcile this state on the next tick.
    try:
        result = client.post("/api/complete", {**claim, "media_id": media})
        if not isinstance(result.get("message"), str):
            raise ScheduleError("Unexpected completion response.")
        return result
    except (Exception, KeyboardInterrupt):
        raise ScheduleError("Completion unconfirmed. Check the queue before retrying.") from None


def _candidates(job):
    if not isinstance(job.get("skip"), list) or not all(isinstance(k, str) for k in job["skip"]):
        raise ScheduleError("Invalid scheduler exclusion list.")
    skip = set(job["skip"])
    if job.get("url") is not None:
        clip = dashboard_video.clip_from_url(job["url"])
        if batch.clip_key(clip) in skip:
            raise ScheduleError("Source already used.")
        # An explicit request must never fall through to an unrelated clip.
        yield 0, clip
        return
    data = json.loads((batch.ROOT / "data" / "clips.json").read_text(encoding="utf-8"))

    def preference(item):
        key = batch.clip_key(item[1])
        if key in REVIEWED:
            return REVIEWED.index(key)
        return len(REVIEWED) + (item[1]["p"] != "ig")

    # The stable sort keeps dashboard Trending order within each group, and
    # the original indices preserve Auto edit's look rotation and thumbnail.
    for index, clip in sorted(batch.queue(data, {}), key=preference):
        duration = clip.get("s")
        if (batch.clip_key(clip) not in skip and isinstance(duration, (int, float))
                and 4 <= duration <= 90):
            yield index, clip


@contextmanager
def _render_budget():
    """Bound even a stalled external renderer on the Linux scheduler."""
    def expired(*_):
        raise TimeoutError("Render budget exhausted.")

    timed = (hasattr(signal, "setitimer") and current_thread() is main_thread()
             and not signal.getitimer(signal.ITIMER_REAL)[0])
    deadline = time.monotonic() + RENDER_SECONDS
    if timed:
        old = signal.signal(signal.SIGALRM, expired)
        signal.setitimer(signal.ITIMER_REAL, RENDER_SECONDS)
    try:
        yield deadline
    finally:
        if timed:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, old)


def _render(job, work):
    with _render_budget() as deadline:
        with (batch.ROOT / ".batch" / "background.mp3").open("rb") as f:
            digest = batch.cache_song(f.read(batch.SONG_LIMIT + 1), work.parent / "songs")
        for attempt, (index, clip) in enumerate(_candidates(job)):
            if attempt >= MAX_ATTEMPTS or time.monotonic() >= deadline:
                break
            try:
                dashboard_video.source(clip)
                path = batch.produce(clip, index, {"songId": digest}, work, lambda _: None)
                return clip, path
            except (ValueError, subprocess.SubprocessError):
                continue
    raise ScheduleError("No usable source in this slot.")


def run_once(client):
    result = client.post("/api/tick", {})
    if "job" not in result:
        raise ScheduleError("Invalid scheduler response.")
    job = result["job"]
    if job is None:
        return result
    claim = _claim(job)
    try:
        scratch = tempfile.TemporaryDirectory(dir=batch.ROOT / ".batch", prefix="slot-")
    except OSError:
        _failed(client, claim)
    with scratch as temp:
        try:
            work = Path(temp) / "render"
            work.mkdir()
            clip, path = _render(job, work)
            # The URL parser already resolved any short links and checked DNS.
            # Avoid re-resolving a short link after a long render. The public
            # deliver() entry point still verifies a caller-supplied clip.
            job = {**job, "url": None}
        except (Exception, KeyboardInterrupt):
            _failed(client, claim)
        return deliver(client, job, clip, path)


def main():
    try:
        result = run_once(Client())
    except ScheduleError as error:
        print(str(error), file=sys.stderr)
        return 1
    except Exception:
        print("Scheduler unavailable. Check the private queue.", file=sys.stderr)
        return 1
    # Never copy remote messages, source URLs or signed upload links into logs.
    print("No render requested." if "job" in result else "Reel delivered to the queue.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
