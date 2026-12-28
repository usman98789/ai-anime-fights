"""Exercise the loopback batch API without downloading clips or writing to Drive."""
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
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
        self.started = Event()
        root = patch.object(dashboard_server, "ROOT", self.root)
        worker = patch.object(dashboard_server, "run_batch", side_effect=lambda *_: self.started.set())
        self.addCleanup(root.stop)
        self.addCleanup(worker.stop)
        root.start()
        self.worker = worker.start()

    def cache(self, content):
        # Mirror the worker's content-addressed cache and use the real ID validator.
        key = sha256(content).hexdigest()
        (self.songs / key).write_bytes(content)
        return key

    def start(self, song_id=None):
        server = dashboard_server.dashboard(None, port=0, song_id=song_id)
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

    def accepted(self, body):
        self.assertEqual(self.request(body)[0], 202)
        self.assertTrue(self.started.wait(2))
        self.worker.assert_called_once()
        return self.worker.call_args.args[1]

    def test_quick_push_uses_default_song_and_fixed_caption(self):
        default = self.cache(b"default")
        self.start(default)
        status, data = self.request()
        self.assertEqual(status, 200)
        self.assertIs(json.loads(data)["defaultSong"], True)
        self.assertNotIn(default.encode(), data)
        settings = self.accepted(dict(self.quick, songId=self.cache(b"other"), text="none",
                                      texts=["replace me"], silent=True, musicvol=0))
        self.assertEqual(settings, dict(self.quick, texts=["makeanime.app"], text="makeanime.app",
                                        songId=default))

    def test_quick_push_needs_a_track_and_validates_the_local_copy(self):
        self.start()
        self.assertIs(json.loads(self.request()[1])["defaultSong"], False)
        self.assertEqual(self.request(self.quick)[0], 422)
        stale = self.cache(b"old")
        (self.songs / stale).write_bytes(b"changed")
        for invalid in ("../track.mp3", "f" * 64, stale):
            self.assertEqual(self.request(dict(self.quick, songId=invalid))[0], 400)
        self.worker.assert_not_called()
        uploaded = self.cache(b"uploaded")
        self.assertEqual(self.accepted(dict(self.quick, songId=uploaded))["songId"], uploaded)

    def test_bad_origin_and_malformed_keys_never_start_a_job(self):
        self.start(self.cache(b"default"))
        self.assertEqual(self.request(self.quick, origin="https://example.org")[0], 403)
        for keys in (None, [], "igDemoClip1", [""], ["igDemoClip1", 5]):
            self.assertEqual(self.request(dict(self.quick, keys=keys))[0], 400)
        self.worker.assert_not_called()

    def test_custom_auto_edit_keeps_its_own_song_and_texts(self):
        self.start(self.cache(b"default"))
        body = {"keys": self.quick["keys"], "text": "rotate", "texts": ["one", "two"],
                "songId": self.cache(b"custom")}
        self.assertEqual(self.accepted(body), body)
