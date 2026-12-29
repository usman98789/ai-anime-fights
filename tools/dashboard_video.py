"""Download public footage with its original sound. Skip tagged music."""

from contextlib import contextmanager
import hashlib
from http.client import HTTPException, HTTPSConnection
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.parse import parse_qs, urljoin, urlsplit

import requests

from .fightedit import loudness, probe

MAX_BYTES = 500 * 1024 * 1024
MAX_REDIRECTS = 5
REDIRECTS = {301, 302, 303, 307, 308}
TT = {"www.tiktok.com", "m.tiktok.com", "tiktok.com"}
SHORT = {"vm.tiktok.com", "vt.tiktok.com"}
EXTRACTORS = {"ig": "Instagram", "yt": "youtube", "tt": "TikTok", "vi": "vimeo"}
UNSUPPORTED = ("Use a public HTTPS Instagram, YouTube, TikTok or Vimeo video link, "
               "or a direct MP4, MOV, M4V or WebM link.")


def _url(value):
    """Parse one URL without accepting credentials, unusual ports or ambiguous hosts."""
    if not isinstance(value, str):
        raise ValueError(UNSUPPORTED)
    value = value.strip()
    if not value.isascii() or len(value) > 8192 or re.search(r"[\s\x00-\x1f\x7f\\]", value):
        raise ValueError(UNSUPPORTED)
    try:
        parts = urlsplit(value)
        host = parts.hostname or ""
        port = parts.port
    except ValueError:
        raise ValueError(UNSUPPORTED) from None
    if (parts.scheme != "https" or port not in (443, None) or parts.username is not None
            or len(host) > 253 or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host)
            or host.endswith((".localhost", ".local", ".internal", ".home.arpa"))):
        raise ValueError(UNSUPPORTED)
    return parts._replace(netloc=host, fragment="")


def _public_ip(host):
    """Reject mixed public/private DNS answers. Connect to the checked IP, never re-resolve the name."""
    try:
        answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as error:
        # Managed cloud runners resolve external hostnames at their enforced
        # egress proxy. Never attempt a direct connection with an unchecked IP.
        if (isinstance(error, socket.gaierror) and os.getenv("CODEX_NETWORK_PROXY_ACTIVE") == "1"
                and os.getenv("HTTPS_PROXY") and os.getenv("CODEX_PROXY_CERT")):
            return None
        raise ValueError("Could not find the public video host.") from None
    addresses = [ipaddress.ip_address(entry[4][0]) for entry in answers]
    if not addresses or any(not ip.is_global or ip.is_multicast or ip.is_reserved or
                            (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo))
                            for ip in addresses):
        raise ValueError("Use a public video host. Private network links are not supported.")
    return str(min(addresses, key=lambda ip: ip.version))


class _PublicHTTPS(HTTPSConnection):
    def connect(self):
        # Keep TLS verification and the HTTP Host header tied to the original host.
        address = getattr(self, "checked_ip", None) or _public_ip(self.host)
        if not address:
            raise ValueError("Local DNS verification unavailable.")
        with socket.create_connection((address, 443), timeout=self.timeout) as sock:
            self.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=self.host)


@contextmanager
def _request(parts):
    checked_ip = _public_ip(parts.hostname)
    if checked_ip is None:
        # Always use the managed proxy, including on redirects. Disable netrc,
        # cookies and ambient authentication for untrusted media links.
        try:
            with requests.Session() as session:
                session.trust_env = False
                with session.get(parts.geturl(), proxies={"https": os.environ["HTTPS_PROXY"]},
                                 headers={"Accept-Encoding": "identity"}, stream=True, timeout=(10, 15),
                                 allow_redirects=False, verify=os.environ["CODEX_PROXY_CERT"]) as result:
                    yield result.raw
        except (requests.RequestException, OSError, HTTPException):
            raise ValueError("The public video host did not return an accessible file.") from None
        return
    connection = _PublicHTTPS(parts.hostname, timeout=15)
    connection.checked_ip = checked_ip
    try:
        target = parts.path or "/"
        if parts.query:
            target += "?" + parts.query
        connection.request("GET", target, headers={"Accept-Encoding": "identity"})
        with connection.getresponse() as response:
            yield response
    except (OSError, HTTPException) as error:
        raise ValueError("Could not retrieve the public video. Check the link or try again.") from error
    finally:
        connection.close()


def _redirect(parts, response, count):
    location = response.getheader("Location")
    if count >= MAX_REDIRECTS or not location or response.status not in REDIRECTS:
        raise ValueError("The video link did not resolve. Paste the full public video URL.")
    return _url(urljoin(parts.geturl(), location))


def _tiktok(parts):
    # Follow only known TikTok short-link shapes, stopping before fetching the page.
    for count in range(MAX_REDIRECTS + 1):
        host, path = parts.hostname, parts.path
        if host in TT:
            match = re.fullmatch(r"/@([a-zA-Z0-9_.]{1,40})/video/([0-9]{15,21})/?", path)
            if match:
                return {"p": "tt", "id": match[2], "by": match[1]}
        if not ((host in SHORT and re.fullmatch(r"/[a-zA-Z0-9_-]{5,40}/?", path))
                or (host in TT and re.fullmatch(r"/t/[a-zA-Z0-9_-]{5,40}/?", path))):
            raise ValueError("Paste the original public TikTok video link.")
        with _request(parts._replace(query="")) as response:
            parts = _redirect(parts, response, count)


def _direct(parts):
    if not parts.path.lower().endswith((".mp4", ".mov", ".m4v", ".webm")):
        raise ValueError(UNSUPPORTED)
    url = parts.geturl()
    return {"p": "url", "id": hashlib.sha256(url.encode()).hexdigest()[:24], "by": parts.hostname, "u": url}


def clip_from_url(url):
    """Build a scheduler clip, keeping dashboard IDs consistent across shared link variants."""
    parts = _url(url)
    host, path = parts.hostname, parts.path
    clip = None
    if host in {"www.instagram.com", "instagram.com", "m.instagram.com"}:
        match = re.fullmatch(r"/(?:([a-zA-Z0-9_.]{1,40})/)?(reel|reels|p)/([a-zA-Z0-9_-]{8,14})/?", path)
        if match:
            clip = {"p": "ig", "id": match[3], "by": match[1] or "", "kind": "p" if match[2] == "p" else "reel"}
    elif host in {"www.youtube.com", "m.youtube.com", "youtube.com", "youtu.be", "www.youtu.be"}:
        if host in {"youtu.be", "www.youtu.be"}:
            ident = path.removeprefix("/").removesuffix("/")
        elif path in {"/watch", "/watch/"}:
            values = parse_qs(parts.query).get("v", [])
            ident = values[0] if len(values) == 1 else ""
        else:
            match = re.fullmatch(r"/(?:shorts|embed)/([a-zA-Z0-9_-]{11})/?", path)
            ident = match[1] if match else ""
        if re.fullmatch(r"[a-zA-Z0-9_-]{11}", ident):
            clip = {"p": "yt", "id": ident, "by": ""}
    elif host in TT | SHORT:
        clip = _tiktok(parts)
    elif host in {"vimeo.com", "www.vimeo.com", "player.vimeo.com"}:
        match = re.fullmatch(r"/(?:video/)?([0-9]{5,12})/?", path)
        if match:
            clip = {"p": "vi", "id": match[1], "by": ""}
    else:
        clip = _direct(parts)
        _public_ip(host)  # Check at scheduling time, and pin fresh DNS for each download hop.
        return clip
    if not clip:
        raise ValueError(UNSUPPORTED)
    clip["u"] = source(clip)
    return clip


def source(clip):
    # Rebuild trusted extractor links from IDs. Never execute an arbitrary URL,
    # path or yt-dlp option supplied by a dashboard or batch file.
    platform, ident = clip.get("p"), clip.get("id")
    if not isinstance(ident, str):
        raise ValueError("Invalid dashboard clip")
    if platform == "ig" and re.fullmatch(r"[a-zA-Z0-9_-]{8,14}", ident):
        kind = "p" if clip.get("kind") == "p" else "reel"
        return f"https://www.instagram.com/{kind}/{ident}/"
    if platform == "yt" and re.fullmatch(r"[a-zA-Z0-9_-]{11}", ident):
        return f"https://www.youtube.com/watch?v={ident}"
    if platform == "tt" and re.fullmatch(r"[0-9]{15,21}", ident):
        handle = clip.get("by", "")
        if isinstance(handle, str) and re.fullmatch(r"@?[a-zA-Z0-9_.]{1,40}", handle):
            return f"https://www.tiktok.com/@{handle.lstrip('@')}/video/{ident}"
    if platform == "vi" and re.fullmatch(r"[0-9]{5,12}", ident):
        return f"https://vimeo.com/{ident}"
    if platform == "url":
        direct = _direct(_url(clip.get("u")))
        if direct["id"] == ident:
            return direct["u"]
    raise ValueError("Invalid dashboard clip")


def _fetch_media(url, target):
    """Bound the raw HTTPS transfer, including redirects and chunked bodies."""
    parts = _url(url)
    deadline = time.monotonic() + 180
    for count in range(MAX_REDIRECTS + 1):
        with _request(parts) as response:
            if response.status in REDIRECTS:
                parts = _redirect(parts, response, count)
                continue
            if response.status != 200 or response.getheader("Content-Encoding", "identity").lower() != "identity":
                raise ValueError("This is not an accessible direct video file.")
            size = response.getheader("Content-Length")
            if size is not None and (not re.fullmatch(r"[0-9]{1,12}", size) or not 0 < int(size) <= MAX_BYTES):
                raise ValueError("Invalid file size or video exceeds the download limit.")
            with target.open("xb") as output:
                while chunk := response.read1(128 * 1024):
                    if time.monotonic() > deadline or output.tell() + len(chunk) > MAX_BYTES:
                        raise ValueError("Video download exceeded the time or size limit.")
                    output.write(chunk)
            if size and target.stat().st_size != int(size):
                raise ValueError("Incomplete video download.")
            return


def _download_direct(url, dest):
    # A file extension or MIME type alone is insufficient. Force a single
    # local demuxer and discard attachments, references, metadata and chapters
    # before passing the clip on to the rest of the rendering pipeline.
    with TemporaryDirectory(dir=dest.parent) as tmp:
        raw, clean = Path(tmp) / "input", Path(tmp) / "video.mkv"
        _fetch_media(url, raw)
        with raw.open("rb") as f:
            magic = f.read(12)
        if magic[4:8] == b"ftyp":
            demux = ["-f", "mov", "-enable_drefs", "0", "-use_absolute_path", "0"]
        elif magic.startswith(b"\x1a\x45\xdf\xa3"):
            demux = ["-f", "matroska"]
        else:
            raise ValueError("Expected a direct MP4, MOV, M4V or WebM file, not a webpage or playlist.")
        media = ["-protocol_whitelist", "file", *demux, "-i", str(raw)]
        try:
            result = subprocess.run([
                "ffprobe", "-v", "error", *media, "-show_entries",
                "format_tags=artist,album,track:stream_tags=artist,album,track", "-of", "json",
            ], capture_output=True, check=True, timeout=20)
            info = json.loads(result.stdout)
            if any(item.get("tags") for item in [info.get("format", {}), *info.get("streams", [])]):
                raise ValueError("Choose footage with original sound and no tagged music.")
            subprocess.run([
                "ffmpeg", "-nostdin", "-v", "error", "-xerror", *media,
                "-map", "0:V:0", "-map", "0:a:0", "-map_metadata", "-1", "-map_chapters", "-1",
                "-c", "copy", str(clean),
            ], capture_output=True, check=True, timeout=120)
        except subprocess.SubprocessError:
            raise ValueError("Use a valid, self-contained video with original audio.") from None
        clean.replace(dest)


def _download_platform(clip, url, dest):
    args = [
        sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist",
        "--no-plugin-dirs", "--use-extractors", EXTRACTORS[clip["p"]],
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
    try:
        result = subprocess.run(args + ["--", url], capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired as error:
        raise ValueError("Download timed out") from error
    if result.returncode or not dest.is_file():
        msg = result.stderr.lower()
        if "requested format is not available" in msg:
            raise ValueError("No video with clip audio available")
        if any(s in msg for s in ("log in", "login", "sign in", "private")):
            raise ValueError("Source requires sign-in")
        raise ValueError("Source unavailable or over the download limit")


def download(clip: dict, folder: Path) -> Path:
    url = source(clip)
    key = clip["p"] + clip["id"]
    folder.mkdir(parents=True, exist_ok=True)
    direct = clip["p"] == "url"
    dest = folder / (key + (".mkv" if direct else ".mp4"))
    try:
        if not dest.exists():
            if direct:
                _download_direct(url, dest)
            else:
                _download_platform(clip, url, dest)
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
