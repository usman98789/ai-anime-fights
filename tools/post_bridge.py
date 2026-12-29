"""Publish one MP4 per Instagram Reel, from the local worker only."""
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlsplit
import warnings

import requests

from .fightedit import BRAND

API = "https://api.post-bridge.com/v1"
HANDLE = "kitemakesgames"
PERMALINK = re.compile(
    rf"https://(?:www\.)?instagram\.com/(?:{re.escape(HANDLE)}/)?(?:reel|reels|p)/[A-Za-z0-9_-]+/?"
)


class PostBridgeError(RuntimeError):
    """A safe error that can also be displayed on the dashboard."""


def read_key():
    # Remove the credential before spawning FFmpeg, yt-dlp or the browser.
    key = os.environ.pop("POST_BRIDGE_API_KEY", "").strip()
    if not key and sys.stdin.isatty():
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                key = getpass.getpass("Post Bridge API key (hidden): ").strip()
            except (getpass.GetPassWarning, EOFError):
                pass
    if not key:
        raise PostBridgeError("Set POST_BRIDGE_API_KEY or start the worker in an interactive terminal.")
    return key


def _identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,160}", value):
        raise PostBridgeError("Invalid Post Bridge identifier. Check the post in Post Bridge.")
    return value


def _configuration(post):
    # Providers may return default configuration objects. Remember their
    # fingerprint so a separately edited draft cannot change Reel settings.
    options = [post.get(key) or {} for key in ("account_configurations", "platform_configurations")]
    return hashlib.sha256(json.dumps(options, sort_keys=True).encode()).hexdigest()


def _write(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data), encoding="utf-8")
    temp.replace(path)


class PostBridge:
    destination_id = "instagram:" + HANDLE
    publishes = True

    def __init__(self, key, receipts):
        self._key = key
        self.receipts = Path(receipts)
        self.account = self._account()

    def _api(self, method, path, **kwargs):
        try:
            response = requests.request(method, API + path, **kwargs,
                                        headers={"Authorization": "Bearer " + self._key},
                                        timeout=(10, 45), allow_redirects=False)
            if response.status_code in (401, 403):
                raise PostBridgeError("Post Bridge denied access. Check the worker's API key and permissions.")
            if response.status_code == 429:
                raise PostBridgeError("Post Bridge rate limit reached. Wait a minute and resume this batch.")
            if not 200 <= response.status_code < 300:
                raise PostBridgeError(f"Post Bridge returned HTTP {response.status_code}. Check the post and resume.")
            data = response.json()
        except (requests.RequestException, ValueError, UnicodeError):
            # Provider errors may include private upload URLs or request details.
            raise PostBridgeError("Could not confirm the Post Bridge response. Resume this batch to check again.") from None
        if not isinstance(data, dict):
            raise PostBridgeError("Unexpected Post Bridge response. Check the account before resuming.")
        return data

    def _account(self):
        matches = []
        offset = 0
        while True:
            response = self._api("GET", "/social-accounts",
                                 params={"platform": "instagram", "limit": 100, "offset": offset})
            rows = response.get("data")
            meta = response.get("meta") or {}
            if not isinstance(rows, list) or not isinstance(meta, dict):
                raise PostBridgeError("Could not verify the Post Bridge account list.")
            matches.extend(row for row in rows if isinstance(row, dict)
                           and row.get("platform") == "instagram"
                           and str(row.get("username")).removeprefix("@").casefold() == HANDLE)
            offset += len(rows)
            if not meta.get("next") and offset >= meta.get("total", offset):
                break
            if not rows or offset >= 10000:
                raise PostBridgeError("Could not verify all Instagram accounts.")
        if len(matches) != 1:
            raise PostBridgeError(f"Expected one Instagram account named @{HANDLE} in Post Bridge.")
        account = matches[0]
        if account.get("needs_reconnect") is not False:
            raise PostBridgeError(f"Reconnect Instagram @{HANDLE} in Post Bridge before publishing.")
        if type(account.get("id")) is not int or account["id"] <= 0:
            raise PostBridgeError("Invalid Instagram account ID.")
        return account["id"]

    def names(self):
        return {path.stem for path in self.receipts.glob("fight-*.mp4.json")
                if json.loads(path.read_text(encoding="utf-8")).get("published")}

    def _upload_media(self, path):
        data = self._api("POST", "/media/create-upload-url", json={
            "name": path.name, "size_bytes": path.stat().st_size, "mime_type": "video/mp4"
        })
        media = _identifier(data.get("media_id"))
        url = data.get("upload_url")
        try:
            parsed = urlsplit(url) if isinstance(url, str) else None
            if not parsed or parsed.scheme != "https" or not parsed.hostname or parsed.username is not None:
                raise PostBridgeError("Invalid Post Bridge upload link.")
            # Use a separate PUT with no Post Bridge Authorization header.
            with path.open("rb") as stream:
                result = requests.put(url, data=stream, headers={"Content-Type": "video/mp4"},
                                      timeout=(15, 300), allow_redirects=False)
            if not 200 <= result.status_code < 300:
                raise PostBridgeError(f"Video upload failed (HTTP {result.status_code}). Resume to retry.")
        except (requests.RequestException, ValueError):
            raise PostBridgeError("Video upload interrupted. Resume to retry.") from None
        return media

    def _validate(self, post, post_id):
        if (post.get("id") != post_id or post.get("social_accounts") != [self.account]
                or type(post.get("is_draft")) is not bool):
            raise PostBridgeError(f"Could not verify the post for @{HANDLE}. Check Post Bridge.")

    def _confirm(self, post_id, post):
        deadline = time.monotonic() + 300
        while True:
            self._validate(post, post_id)
            if post["is_draft"]:
                raise PostBridgeError("Post Bridge still shows a draft. Resume to check it again.")
            if post.get("status") == "failed":
                raise PostBridgeError(f"Instagram publishing failed. Review post {post_id} in Post Bridge.")
            if post.get("status") == "posted":
                results = self._api("GET", "/post-results",
                                    params={"post_id": post_id, "platform": "instagram"})
                for row in results.get("data") or []:
                    if row.get("post_id") != post_id or row.get("social_account_id") != self.account:
                        continue
                    if row.get("success") is not True:
                        raise PostBridgeError(f"Instagram did not confirm publication. Check post {post_id}.")
                    info = row.get("platform_data") or {}
                    url = str(info.get("url", "")).split("?")[0]
                    return url if PERMALINK.fullmatch(url) else f"Post Bridge {post_id}"
            if time.monotonic() >= deadline:
                raise PostBridgeError("Still waiting for Instagram. Resume this batch to check the same post.")
            time.sleep(5)
            post = self._api("GET", "/posts/" + post_id)

    def upload(self, path):
        if not re.fullmatch(r"fight-[\w-]+\.mp4", path.name) or not path.is_file() or not path.stat().st_size:
            raise PostBridgeError("Expected a rendered dashboard MP4.")
        self.receipts.mkdir(parents=True, exist_ok=True, mode=0o700)
        receipt = self.receipts / (path.name + ".json")
        if receipt.exists():
            state = json.loads(receipt.read_text(encoding="utf-8"))
            if state["account"] != self.account:
                raise PostBridgeError("The connected account changed. Review the previous post before continuing.")
            if state.get("published"):
                return state["published"]
            post_id = _identifier(state["post_id"])
            post = self._api("GET", "/posts/" + post_id)
        else:
            media = self._upload_media(path)
            # Allocate the post as a draft. Even a lost create response cannot
            # publish a Reel before we have a durable ID for recovery.
            post = self._api("POST", "/posts", json={"caption": BRAND, "media": [media],
                                                     "social_accounts": [self.account], "is_draft": True})
            post_id = _identifier(post.get("id"))
            state = {"account": self.account, "post_id": post_id, "media": media,
                     "configuration": _configuration(post)}
            _write(receipt, state)
        self._validate(post, post_id)
        if post["is_draft"]:
            if _configuration(post) != state["configuration"]:
                raise PostBridgeError("The draft settings changed. Review it in Post Bridge before continuing.")
            if self._account() != self.account:
                raise PostBridgeError(f"The connection for @{HANDLE} changed. Restart the worker.")
            # Bind both destination and media on the publish request too.
            post = self._api("PATCH", "/posts/" + post_id, json={
                "is_draft": False, "scheduled_at": None, "caption": BRAND,
                "social_accounts": [self.account], "media": [state["media"]]
            })
        state["published"] = self._confirm(post_id, post)
        _write(receipt, state)
        return state["published"]
