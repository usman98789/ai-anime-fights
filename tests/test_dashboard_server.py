"""Exercise the loopback API without downloading clips or publishing anything."""
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
import unittest
from unittest.mock import patch

from tools import dashboard_server


class DashboardServerTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.songs = self.root / ".batch" / "songs"
        self.songs.mkdir(parents=True)
        self.quick = {"preset": "makeanime", "keys": ["igDemoClip2", "igDemoClip1"]}
        self.live = dict(self.quick, publishTo="kitemakesgames")
        self.journal = {"id": "a" * 64, "next": "igDemoClip1", "count": 2}
        root = patch.object(dashboard_server, "ROOT", self.root)
        worker = patch.object(dashboard_server, "run_batch")
        pending = patch.object(dashboard_server, "pending_publication", return_value=None)
        self.addCleanup(root.stop)
        self.addCleanup(worker.stop)
        self.addCleanup(pending.stop)
        root.start()
        self.worker = worker.start()
        self.pending = pending.start()

    def cache(self, content):
        # Mirror the worker's content-addressed cache and use the real ID validator.
        key = sha256(content).hexdigest()
        (self.songs / key).write_bytes(content)
        return key

    def start(self, song_id=None, local=False):
        server = dashboard_server.dashboard(None, local=local, port=0, song_id=song_id)
        self.port = server.server_port
        thread = Thread(target=server.serve_forever, args=(.01,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)

    def request(self, body=None, origin=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            if body is None:
                conn.request("GET", "/api/batch")
            else:
                headers = {"Origin": origin or f"http://127.0.0.1:{self.port}", "Content-Type": "application/json"}
                conn.request("POST", "/api/batch", json.dumps(body), headers)
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()

    def finish(self, body):
        self.assertEqual(self.request(body)[0], 202)
        until = time.monotonic() + 2
        while time.monotonic() < until:
            status, data = self.request()
            self.assertEqual(status, 200)
            state = json.loads(data)
            if not state["running"]:
                return state
            time.sleep(.01)
        self.fail("Loopback test worker did not finish")

    def accepted(self, body):
        self.finish(body)
        self.worker.assert_called_once()
        return self.worker.call_args.args[1]

    def test_quick_push_uses_default_song_and_fixed_caption(self):
        default = self.cache(b"default")
        self.start(default)
        status, data = self.request()
        self.assertEqual(status, 200)
        self.assertIs(json.loads(data)["defaultSong"], True)
        self.assertEqual(json.loads(data)["account"], "kitemakesgames")
        self.assertEqual(json.loads(data)["results"], [])
        self.assertIsNone(json.loads(data)["pending"])
        self.assertNotIn(default.encode(), data)
        settings = self.accepted(dict(self.live, songId=self.cache(b"other"), text="none",
                                      texts=["replace me"], silent=True, musicvol=0))
        self.assertEqual(settings, dict(self.quick, texts=["makeanime.app"], text="makeanime.app",
                                        songId=default))

    def test_quick_push_needs_a_track_and_validates_the_local_copy(self):
        self.start()
        self.assertIs(json.loads(self.request()[1])["defaultSong"], False)
        self.assertEqual(self.request(self.live)[0], 422)
        stale = self.cache(b"old")
        (self.songs / stale).write_bytes(b"changed")
        for invalid in ("../track.mp3", "f" * 64, stale):
            self.assertEqual(self.request(dict(self.live, songId=invalid))[0], 400)
        self.worker.assert_not_called()
        uploaded = self.cache(b"uploaded")
        self.assertEqual(self.accepted(dict(self.live, songId=uploaded))["songId"], uploaded)

    def test_live_requires_explicit_target_on_quick_and_custom_requests(self):
        self.start(self.cache(b"default"))
        for settings in (self.quick, {"keys": self.quick["keys"]}):
            self.assertEqual(self.request(settings)[0], 403)
            self.assertEqual(self.request(dict(settings, publishTo="anotheraccount"))[0], 403)
        self.worker.assert_not_called()

    def test_only_confirmed_resume_can_continue_the_pending_journal(self):
        self.pending.return_value = self.journal
        self.start()
        self.assertEqual(json.loads(self.request()[1])["pending"], self.journal)
        resume = {"resumeId": self.journal["id"]}
        self.assertEqual(self.request(resume)[0], 403)
        for body in (self.live, dict(self.live, resumeId="b" * 64), dict(self.live, resumeId=None)):
            status, data = self.request(body)
            self.assertEqual(status, 409)
            self.assertIn("error", json.loads(data))
        self.worker.assert_not_called()
        self.assertEqual(self.accepted(dict(resume, publishTo="kitemakesgames")), resume)

    def test_resume_ignores_new_selection_and_settings(self):
        self.start(self.cache(b"default"))
        self.pending.return_value = self.journal
        request = dict(self.live, resumeId=self.journal["id"], text="none", songId="../unexpected")
        self.assertEqual(self.accepted(request), {"resumeId": self.journal["id"]})

    def test_stale_resume_cannot_start_fresh_publication(self):
        self.start(self.cache(b"default"))
        status, data = self.request(dict(self.live, resumeId=self.journal["id"]))
        self.assertEqual(status, 409)
        self.assertIn("error", json.loads(data))
        self.worker.assert_not_called()

    def test_unreadable_journal_blocks_new_publications(self):
        self.start(self.cache(b"default"))
        self.pending.side_effect = KeyError("private journal field")
        for body in (None, self.live):
            status, data = self.request(body)
            self.assertEqual(status, 500)
            self.assertNotIn("private journal field", json.loads(data)["error"])
        self.worker.assert_not_called()

    def test_duplicate_live_click_does_not_start_a_second_publication(self):
        self.start(self.cache(b"default"))
        release = Event()
        done = Event()

        def publish(*_):
            release.wait(3)
            done.set()

        self.worker.side_effect = publish
        try:
            self.assertEqual(self.request(self.live)[0], 202)
            self.pending.return_value = self.journal
            state = json.loads(self.request()[1])
            self.assertIs(state["running"], True)
            self.assertIsNone(state["pending"])
            self.assertEqual(self.request(self.live)[0], 409)
        finally:
            release.set()
        self.assertTrue(done.wait(2))
        self.worker.assert_called_once()

    def test_bad_origin_and_malformed_keys_never_start_a_job(self):
        self.start(self.cache(b"default"))
        self.assertEqual(self.request(self.live, origin="https://example.org")[0], 403)
        for keys in (None, [], "igDemoClip1", [""], ["igDemoClip1", 5]):
            self.assertEqual(self.request(dict(self.live, keys=keys))[0], 400)
        self.assertEqual(self.request(dict(self.live, preset="unknown"))[0], 400)
        self.assertEqual(self.request(dict(self.live, preset=None, texts="bad"))[0], 400)
        self.worker.assert_not_called()

    def test_custom_auto_edit_keeps_its_own_song_and_texts(self):
        self.start(self.cache(b"default"))
        body = {"keys": self.quick["keys"], "text": "rotate", "texts": ["one", "two"],
                "songId": self.cache(b"custom")}
        request = dict(body, publishTo="kitemakesgames", account="anotheraccount", apiKey="ignored",
                       destination="ignored", caption="ignored", song="/tmp/ignored")
        self.assertEqual(self.accepted(request), body)

    def test_live_custom_batch_requires_music_too(self):
        self.start()
        body = {"keys": self.quick["keys"], "publishTo": "kitemakesgames", "texts": ["one"]}
        self.assertEqual(self.request(body)[0], 422)
        self.worker.assert_not_called()
        key = self.cache(b"selected")
        self.assertEqual(self.accepted(dict(body, songId=key))["songId"], key)

    def test_local_custom_render_still_allows_no_music(self):
        self.start(local=True)
        body = {"keys": self.quick["keys"], "texts": ["test"]}
        self.assertEqual(self.accepted(body), body)
        self.pending.assert_not_called()

    def test_results_include_only_public_instagram_permalinks_and_reset(self):
        self.start(self.cache(b"default"))
        url = "https://www.instagram.com/reel/Ab_-123/"
        names = ["fight-igOne.mp4", "fight-igTwo.mp4", "fight-igThree.mp4"]

        def publish(_, settings, report):
            report(f"Published {names[0]} · {url}")
            report(f"Published {names[1]} · Post Bridge private-receipt")
            report(f"Published {names[2]}")
            report("Published 3 of 3 edits.")

        self.worker.side_effect = publish
        state = self.finish(self.live)
        self.assertEqual(state["message"], "Published 3 of 3 edits.")
        self.assertEqual(state["saved"], names)
        self.assertEqual(state["results"], [{"name": names[0], "url": url},
                                            {"name": names[1], "url": None},
                                            {"name": names[2], "url": None}])
        self.assertNotIn("private-receipt", json.dumps(state))
        self.worker.side_effect = lambda _, settings, report: report(
            "Published fight-igFour.mp4 · https://www.instagram.com.evil.example/reel/secret/")
        state = self.finish(self.live)
        self.assertEqual(state["saved"], ["fight-igFour.mp4"])
        self.assertEqual(state["results"], [{"name": "fight-igFour.mp4", "url": None}])
        self.assertNotIn("secret", json.dumps(state))

    def test_local_render_needs_no_publish_target_and_hides_paths(self):
        self.start(self.cache(b"default"), local=True)
        self.worker.side_effect = lambda _, settings, report: report(
            "Saved fight-igDemoClip2.mp4 · /private/render/fight-igDemoClip2.mp4")
        state = self.finish(self.quick)
        self.assertIsNone(state["account"])
        self.assertIsNone(state["pending"])
        self.pending.assert_not_called()
        self.assertIs(state["local"], True)
        self.assertEqual(state["saved"], ["fight-igDemoClip2.mp4"])
        self.assertEqual(state["results"], [{"name": "fight-igDemoClip2.mp4", "url": None}])
        self.assertNotIn("/private", json.dumps(state))

    def test_only_safe_post_bridge_errors_reach_the_browser(self):
        self.start(self.cache(b"default"))
        self.worker.side_effect = dashboard_server.PostBridgeError("Reconnect Instagram.")
        self.assertEqual(self.finish(self.live)["message"], "Reconnect Instagram.")
        self.worker.side_effect = RuntimeError("private credential")
        with patch("builtins.print"):
            state = self.finish(self.live)
        self.assertNotIn("private credential", json.dumps(state))
        self.assertIn("Batch stopped", state["message"])
