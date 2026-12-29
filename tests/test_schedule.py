"""Offline queue tests. No real lease, key, source download or publication."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call, patch

from tools import batch, schedule


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / ".batch").mkdir()
        (self.root / ".batch/background.mp3").write_bytes(b"private song")
        (self.root / "data").mkdir()
        self.first = {"p": "ig", "id": "DhWVxQeBsP0", "s": 20, "t": "A test"}
        self.second = {"p": "ig", "id": "DhWCeUliKQR", "s": 20}
        self.clips = [{"p": "yt", "id": "0123456789A", "s": 15, "v": 500},
                      {"p": "ig", "id": "Ordinary12", "s": 30, "v": 100},
                      self.second, self.first]
        self.dashboard(self.clips)
        self.file = self.root / "first.mp4"
        self.file.write_bytes(b"fake mp4")
        self.claim = {"id": "slot-id", "lease": "private-lease"}
        self.job = {**self.claim, "url": None, "skip": []}
        self.url = "https://media.example.com/put?signature=private"
        self.upload = {"media_id": "media-id", "upload_url": self.url}
        self.client = Mock()
        self.client.post.side_effect = self.post
        self.mock(batch, "ROOT", new=self.root)
        self.put = self.mock(schedule.requests, "put", side_effect=self.fake_put)
        self.cache = self.mock(batch, "cache_song", return_value="local-cache-id")
        self.produce = self.mock(batch, "produce", return_value=self.file)
        self.no_live_http = self.mock(schedule.requests.sessions.Session, "send",
                                      side_effect=AssertionError("Unexpected HTTP request"))

    def mock(self, owner, name, **kwargs):
        p = patch.object(owner, name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def dashboard(self, clips):
        (self.root / "data/clips.json").write_text(json.dumps(clips))

    def post(self, endpoint, payload):
        return {
            "/api/tick": {"job": self.job, "message": "leased"},
            "/api/upload": self.upload,
            "/api/complete": {"message": "done"},
            "/api/fail": {"message": "failed"},
        }[endpoint]

    def fake_put(self, url, **kwargs):
        self.assertEqual(url, self.url)
        self.assertFalse(kwargs["allow_redirects"])
        self.assertEqual(kwargs["headers"], {"Content-Type": "video/mp4"})
        self.assertEqual(kwargs["data"].read(), b"fake mp4")
        return Mock(status_code=200)

    def test_private_transport_is_fixed_and_no_redirects(self):
        with patch.object(schedule.os, "environ", {"KITE_SITE_TOKEN": "fake-token"}), \
                patch.object(schedule.requests, "post") as post:
            client = schedule.Client()
            self.assertNotIn("KITE_SITE_TOKEN", schedule.os.environ)
            post.return_value.status_code = 200
            post.return_value.json.return_value = {"job": None}
            self.assertEqual(schedule.run_once(client), {"job": None})
            args, kwargs = post.call_args
            self.assertEqual(args, ("https://kite-reels-queue.trimraccoon128.chatgpt.site/api/tick",))
            self.assertFalse(kwargs["allow_redirects"])
            self.assertEqual(kwargs["json"], {})
            self.assertEqual(kwargs["headers"], {"OAI-Sites-Authorization": "Bearer fake-token",
                                                "Content-Type": "application/json"})
            with self.assertRaises(schedule.ScheduleError):
                client.post("//other.example.org/api/tick", {})
            self.assertEqual(post.call_count, 1)
            post.return_value.status_code = 302
            with self.assertRaises(schedule.ScheduleError):
                client.post("/api/tick", {})
            self.cache.assert_not_called()
            self.put.assert_not_called()

    def test_claim_render_upload_and_complete_one(self):
        result = schedule.run_once(self.client)
        self.assertEqual(result, {"message": "done"})
        self.assertEqual(self.produce.call_count, 1)
        clip, index, settings, work, _report = self.produce.call_args.args
        self.assertEqual((index, clip), (3, self.first))
        self.assertEqual(batch.caption_for(settings, index), "makeanime.app")
        self.assertEqual(settings["songId"], "local-cache-id")
        self.assertTrue(work.is_relative_to(self.root / ".batch"))
        self.cache.assert_called_once_with(b"private song", work.parent / "songs")
        self.assertFalse(work.parent.exists())
        self.assertEqual(self.client.post.call_args_list, [
            call("/api/tick", {}),
            call("/api/upload", {**self.claim, "key": schedule.REVIEWED[0], "size": 8,
                                 "url": "https://www.instagram.com/reel/DhWVxQeBsP0/", "label": "A test"}),
            call("/api/complete", {**self.claim, "media_id": "media-id"})
        ])

    def test_unavailable_reviewed_clips_fall_back_to_eligible_trending(self):
        bad = [dict(self.first, id=f"SkipClip{i}", v=1000, s=s) for i, s in enumerate([None, 3, 91])]
        self.dashboard(self.clips + bad)
        self.job["skip"] = [schedule.REVIEWED[0]]
        self.produce.side_effect = [ValueError("source unavailable"), self.file]
        schedule.run_once(self.client)
        self.assertEqual([args.args[0] for args in self.produce.call_args_list], [self.second, self.clips[1]])
        self.put.assert_called_once()

    def test_explicit_url_preserves_identity_or_fails_without_substitution(self):
        self.job["url"] = "https://instagram.com/reel/Explicit01/?utm=private"
        schedule.run_once(self.client)
        self.assertEqual(self.produce.call_args.args[0]["id"], "Explicit01")
        self.assertEqual(self.client.post.call_args_list[1].args[1]["url"],
                         "https://www.instagram.com/reel/Explicit01/")
        self.job["skip"] = ["igExplicit01"]
        self.produce.reset_mock()
        with self.assertRaises(schedule.ScheduleError):
            schedule.run_once(self.client)
        self.produce.assert_not_called()
        self.assertEqual(self.client.post.call_args.args[0], "/api/fail")
        self.assertNotIn("private", self.client.post.call_args.args[1]["error"])

    def test_render_deadline_stops_candidate_selection(self):
        with patch.object(schedule.time, "monotonic", side_effect=[0, schedule.RENDER_SECONDS + 1]):
            with self.assertRaises(schedule.ScheduleError):
                schedule.run_once(self.client)
        self.produce.assert_not_called()
        self.put.assert_not_called()
        self.assertEqual(self.client.post.call_args.args[0], "/api/fail")

    def test_explicit_failure_never_selects_a_dashboard_alternative(self):
        self.job["url"] = "https://instagram.com/reel/Explicit01/"
        self.produce.side_effect = ValueError("unavailable")
        with self.assertRaises(schedule.ScheduleError):
            schedule.run_once(self.client)
        self.produce.assert_called_once()
        self.put.assert_not_called()
        self.assertEqual(self.client.post.call_args.args[0], "/api/fail")

    def test_failure_is_bounded_and_redacted(self):
        self.dashboard([dict(self.first, id=f"FreshClip{i}") for i in range(11)])
        self.produce.side_effect = ValueError("SECRET")
        with self.assertRaises(schedule.ScheduleError) as error:
            schedule.run_once(self.client)
        self.assertNotIn("SECRET", str(error.exception))
        self.assertEqual(self.produce.call_count, 10)
        self.put.assert_not_called()
        self.assertEqual(self.client.post.call_args.args[0], "/api/fail")
        self.assertNotIn("SECRET", str(self.client.post.call_args))

    def test_prerender_never_uploads_a_skipped_or_mismatched_source(self):
        self.job["skip"] = [schedule.REVIEWED[0]]
        with self.assertRaises(schedule.ScheduleError):
            schedule.deliver(self.client, self.job, self.first, self.file)
        self.job.update(skip=[], url="https://instagram.com/reel/Another123/")
        with self.assertRaises(schedule.ScheduleError):
            schedule.deliver(self.client, self.job, self.first, self.file)
        self.put.assert_not_called()
        self.assertEqual([c.args[0] for c in self.client.post.call_args_list], ["/api/fail"] * 2)

    def test_invalid_upload_destinations_and_redirects_never_complete(self):
        for url in ("http://media.example.com/", "https://login:pw@media.example.com/"):
            self.upload["upload_url"] = url
            with self.assertRaises(schedule.ScheduleError):
                schedule.deliver(self.client, self.job, self.first, self.file)
        self.put.assert_not_called()
        self.upload["upload_url"] = self.url
        self.put.side_effect = [Mock(status_code=307), OSError(self.url)]
        for _ in range(2):
            with self.assertRaises(schedule.ScheduleError) as error:
                schedule.deliver(self.client, self.job, self.first, self.file)
            self.assertNotIn(self.url, str(error.exception))
        self.assertEqual([c.args[0] for c in self.client.post.call_args_list],
                         ["/api/upload", "/api/fail"] * 4)

    def test_ambiguous_completion_never_fails_or_retries_the_slot(self):
        self.client.post.side_effect = [self.upload, TimeoutError(self.url)]
        with self.assertRaisesRegex(schedule.ScheduleError, "Completion unconfirmed"):
            schedule.deliver(self.client, self.job, self.first, self.file)
        self.assertEqual([c.args[0] for c in self.client.post.call_args_list],
                         ["/api/upload", "/api/complete"])
        self.put.assert_called_once()
        self.produce.assert_not_called()

    def test_cli_never_prints_untrusted_status_or_raw_failures(self):
        output = StringIO()
        with patch.object(schedule, "Client", return_value=self.client), \
                redirect_stdout(output), redirect_stderr(output):
            self.client.post.side_effect = [{"job": None, "message": self.url}, OSError(self.url)]
            self.assertEqual(schedule.main(), 0)
            self.assertEqual(schedule.main(), 1)
        self.assertNotIn(self.url, output.getvalue())
