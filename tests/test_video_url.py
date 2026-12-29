"""Offline URL routing, bounded downloads and generated video checks."""

from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import dashboard_video as video


def response(data=b"", *, location=None, **headers):
    result = BytesIO(data)
    result.status = 302 if location is not None else 200
    result.getheader = dict(headers, Location=location).get
    return nullcontext(result)


def dns(*addresses):
    return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM,
             socket.IPPROTO_TCP, "", (ip, 443)) for ip in addresses]


class VideoUrlTests(unittest.TestCase):
    def test_canonical_links_match_dashboard_ids(self):
        youtube = "https://www.youtube.com/watch?v=abc-Ef123_0"
        tiktok = "https://www.tiktok.com/@example.1/video/7012345678987654321"
        for url, canonical, key in [
            ("https://instagram.com/reel/AbCD12_-34/?igsh=test",
             "https://www.instagram.com/reel/AbCD12_-34/", "igAbCD12_-34"),
            ("https://www.instagram.com/example/p/AbCD12_-34/",
             "https://www.instagram.com/p/AbCD12_-34/", "igAbCD12_-34"),
            ("https://m.youtube.com/watch?v=abc-Ef123_0&t=30", youtube, "ytabc-Ef123_0"),
            ("https://youtu.be/abc-Ef123_0?si=abc", youtube, "ytabc-Ef123_0"),
            ("https://youtube.com/shorts/abc-Ef123_0", youtube, "ytabc-Ef123_0"),
            ("https://youtube.com/embed/abc-Ef123_0", youtube, "ytabc-Ef123_0"),
            (tiktok + "?lang=en", tiktok, "tt7012345678987654321"),
            ("https://player.vimeo.com/video/123456789", "https://vimeo.com/123456789", "vi123456789"),
        ]:
            with self.subTest(url=url):
                clip = video.clip_from_url(url)
                self.assertEqual(clip["p"] + clip["id"], key)
                self.assertEqual(clip["u"], canonical)
                self.assertEqual(video.source(dict(clip, u="file:///tmp/untrusted")), canonical)

    def test_untrusted_urls_are_rejected_without_network(self):
        with patch.object(video, "_request") as fetch, patch.object(video.socket, "getaddrinfo") as resolve:
            for url in [
                None, {}, "file:///tmp/private.mp4", "http://cdn.example.com/file.mp4",
                "https://user:password@cdn.example.com/file.mp4", "https://cdn.example.com:8080/file.mp4",
                "https://localhost/file.mp4", "https://127.0.0.1/file.mp4", "https://[::1]/file.mp4",
                "https://cdn.example.com\\@127.0.0.1/file.mp4", "https://cdn.example.com/file.m3u8",
                "https://www.youtube.com.example.org/watch?v=abc-Ef123_0", "https://youtu.be/../../../etc",
                "https://youtube.com/playlist?list=one", "https://youtube.com/watch?v=abc-Ef123_0&v=def",
                "https://instagram.com/profile/", "https://www.tiktok.com/@bad/video/xyz",
            ]:
                with self.subTest(url=url), self.assertRaises(ValueError):
                    video.clip_from_url(url)
            fetch.assert_not_called()
            resolve.assert_not_called()

    def test_tiktok_short_links_are_bounded_and_cannot_leave_tiktok(self):
        short = "https://vt.tiktok.com/Zabc123/?share=1"
        full = "https://www.tiktok.com/@example/video/7012345678987654321"
        with patch.object(video, "_request", side_effect=[
                response(location="https://www.tiktok.com/t/Zabc123/"), response(location=full + "?tracking=1")
        ]) as fetch:
            clip = video.clip_from_url(short)
            self.assertEqual(clip["u"], full)
            self.assertEqual(clip["by"], "example")
            self.assertEqual(fetch.call_count, 2)
        for location in ("https://elsewhere.example/clip.mp4", "http://vt.tiktok.com/Zabc123/",
                         "https://www.tiktok.com/download", "https://127.0.0.1/clip.mp4"):
            with self.subTest(location=location), patch.object(video, "_request", return_value=response(
                    location=location)) as fetch:
                with self.assertRaises(ValueError):
                    video.clip_from_url(short)
                fetch.assert_called_once()
        with patch.object(video, "_request", side_effect=lambda _: response(location=short)) as fetch:
            with self.assertRaises(ValueError):
                video.clip_from_url(short)
            self.assertEqual(fetch.call_count, video.MAX_REDIRECTS + 1)

    def test_private_mixed_and_changed_dns_answers_cannot_be_connected(self):
        url = "https://cdn.example.com/original.mp4"
        with patch.object(video.socket, "create_connection") as connect:
            for forbidden in ("127.0.0.1", "10.1.0.1", "169.254.169.254", "fd00::1", "::1", "224.0.0.1"):
                with self.subTest(forbidden=forbidden), patch.object(
                        video.socket, "getaddrinfo", return_value=dns("93.184.216.34", forbidden)):
                    with self.assertRaises(ValueError):
                        video.clip_from_url(url)
            with TemporaryDirectory() as tmp, patch.object(
                    video.socket, "getaddrinfo", side_effect=[dns("93.184.216.34"), dns("192.168.0.10")]):
                clip = video.clip_from_url(url)
                with self.assertRaises(ValueError):
                    video.download(clip, Path(tmp))
                self.assertFalse(list(Path(tmp).iterdir()))
            connect.assert_not_called()

    def test_managed_proxy_resolves_remote_hosts_without_direct_connections(self):
        url = "https://cdn.example.com/clip.mp4"
        env = {"CODEX_NETWORK_PROXY_ACTIVE": "1", "HTTPS_PROXY": "http://proxy.test:443",
               "CODEX_PROXY_CERT": "/proxy.pem"}
        with patch.dict(video.os.environ, env, clear=True), patch.object(
                video.socket, "getaddrinfo", side_effect=socket.gaierror()), patch.object(
                video.requests.Session, "get") as get, patch.object(video.socket, "create_connection") as direct:
            clip = video.clip_from_url(url)
            with video._request(video._url(clip["u"])):
                pass
            self.assertEqual(get.call_args.kwargs["proxies"], {"https": env["HTTPS_PROXY"]})
            self.assertEqual(get.call_args.kwargs["verify"], env["CODEX_PROXY_CERT"])
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            direct.assert_not_called()
            with patch.dict(video.os.environ, {}, clear=True), self.assertRaises(ValueError):
                video.clip_from_url(url)

    def test_tls_uses_checked_ip_and_original_hostname(self):
        conn = video._PublicHTTPS("cdn.example.com", timeout=15)
        with patch.object(video.socket, "getaddrinfo", return_value=dns("93.184.216.34")), \
                patch.object(video.socket, "create_connection") as connect, \
                patch.object(video.ssl, "create_default_context") as context:
            conn.connect()
            connect.assert_called_once_with(("93.184.216.34", 443), timeout=15)
            context.return_value.wrap_socket.assert_called_once_with(
                connect.return_value.__enter__.return_value, server_hostname="cdn.example.com")
            conn.close()


class DirectDownloadTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        host = patch.object(video, "_public_ip", return_value="93.184.216.34")
        self.addCleanup(host.stop)
        host.start()
        self.clip = video.clip_from_url("https://CDN.example.com/original.mp4?sig=sample#ignore")

    def test_safe_stable_keys_without_query_in_filenames(self):
        self.assertEqual(self.clip["u"], "https://cdn.example.com/original.mp4?sig=sample")
        self.assertRegex(self.clip["p"] + self.clip["id"], r"^url[0-9a-f]{24}$")
        self.assertEqual(self.clip, video.clip_from_url(self.clip["u"]))
        for override in ({"id": "../bad"}, {"u": "https://cdn.example.com/other.mp4"}):
            with self.assertRaises(ValueError):
                video.source(dict(self.clip, **override))

    def test_reject_redirects_playlists_truncation_and_size_before_probe(self):
        for reply in [
            response(location="file:///tmp/private.mp4"), response(location="http://cdn.example.com/file.mp4"),
            response(location="https://127.0.0.1/video.mp4"), response(b"#EXTM3U\nlocal.ts"),
            response(b"html"), response(b"bad", **{"Content-Length": "8"}),
            response(b"", **{"Content-Length": "99999"}), response(b"x" * 33),
        ]:
            with self.subTest(reply=reply), patch.object(video, "MAX_BYTES", 32), \
                    patch.object(video, "_request", return_value=reply), patch.object(video.subprocess, "run") as run:
                with self.assertRaises(ValueError):
                    video.download(self.clip, self.root)
                run.assert_not_called()
                self.assertFalse(list(self.root.iterdir()))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_self_contained_media_keeps_audio_and_rejects_silent_or_tagged_files(self):
        # Generate only a solid colour and a test tone, with no remote media.
        def generate(fmt, audio, extra):
            codecs = ("libx264", "aac") if fmt == "mp4" else ("libvpx-vp9", "libopus")
            return subprocess.check_output([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=green:s=160x90:r=30:d=1.2",
                "-f", "lavfi", "-i", audio, "-c:v", codecs[0], "-c:a", codecs[1],
                *(["-movflags", "frag_keyframe+empty_moov"] if fmt == "mp4" else []),
                *extra, "-f", fmt, "-",
            ])

        tone = "sine=f=1100:d=1.2"
        for fmt in ("mp4", "webm"):
            media = generate(fmt, tone, [])
            clip = video.clip_from_url("https://cdn.example.com/file." + fmt)
            with self.subTest(fmt=fmt), patch.object(video, "_request", side_effect=[
                    response(location="https://media.example.com/public"), response(media)
            ]), patch.object(video, "_download_platform") as platform:
                result = video.download(clip, self.root)
                platform.assert_not_called()
                w, h, duration, audio = video.probe(result)
                self.assertEqual((w, h, audio), (160, 90, True))
                self.assertAlmostEqual(duration, 1.2, delta=.1)
                result.unlink()
        for data in (generate("mp4", "anullsrc=d=1.2", []), generate("mp4", tone, ["-metadata", "artist=Test"]),
                     b"\x00\x00\x00\x14ftyp#EXTM3U\n"):
            with patch.object(video, "_request", return_value=response(data)), self.assertRaises(ValueError):
                video.download(self.clip, self.root)
            self.assertFalse(list(self.root.iterdir()))
