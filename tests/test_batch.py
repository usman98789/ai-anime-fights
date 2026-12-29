"""Offline batch, source selection, recovery and dashboard checks."""
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import batch, dashboard_video


class BatchTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.dest = batch.Directory(self.root)
        self.work = self.root / "work"
        self.clips = [{"p": "ig", "id": f"DemoClip{n}", "s": 5, "v": 100-n} for n in range(7)]
        (self.root / "data").mkdir()
        (self.root / "data/clips.json").write_text(json.dumps(self.clips))
        self.keys = [batch.clip_key(c) for c in self.clips]
        self.names = [f"fight-{key}.mp4" for key in self.keys]
        self.settings = {"keys": self.keys, "texts": ["one", "two", "three"], "text": "rotate"}
        self.patch("ROOT", self.root)
        self.fetch = self.patch("download", side_effect=self.fake_download)
        self.cleanup = self.patch("source_cleanup", return_value="crop=iw:400:0:30")
        self.render = self.patch("render", side_effect=self.fake_render)
        self.patch("probe", return_value=(1080, 1920, 5, True))
        self.patch("loudness", return_value=-15)

    def patch(self, attr, *args, **kwargs):
        p = patch.object(batch, attr, *args, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def fake_download(self, clip, folder):
        folder.mkdir(exist_ok=True)
        path = folder / (batch.clip_key(clip) + ".video")
        path.write_bytes(b"source")
        return path

    def fake_render(self, original, temp, **kwargs):
        self.assertTrue(kwargs["flip"])
        self.assertEqual(self.cleanup.call_args.args, (original, original.stem))
        self.assertEqual(kwargs["cleanup"], "crop=iw:400:0:30")
        self.assertFalse(kwargs["silent"])
        self.assertEqual((kwargs["clipvol"], kwargs["musicvol"]), (100, 60))
        self.assertEqual(kwargs["thumbnail"].stem, original.stem)
        temp.write_text(kwargs["text"])
        return {"dur": 5, "look": "neon"}

    def run_job(self, settings=None):
        return batch.run_batch(self.dest, self.settings if settings is None else settings,
                               report=lambda _: None, work_root=self.work)

    def test_limit_and_skip_existing(self):
        self.assertEqual(self.run_job({}), self.names[:3])
        self.assertEqual(self.run_job(), self.names[3:6])
        self.assertEqual(self.render.call_count, 6)
        self.assertEqual((self.root / self.names[4]).read_text(), "two")

    def test_unavailable_duplicates_and_stale_keys(self):
        def fetch(clip, folder):
            if clip == self.clips[1]:
                raise ValueError("Source unavailable")
            return self.fake_download(clip, folder)
        self.fetch.side_effect = fetch
        selected = ["stale", self.keys[1], self.keys[2], self.keys[2], self.keys[5]]
        self.assertEqual(self.run_job(dict(self.settings, keys=selected, text="one")),
                         [self.names[2], self.names[5]])
        self.assertEqual(self.fetch.call_count, 3)
        self.assertEqual((self.root / self.names[2]).read_text(), "one")

    def test_ambiguous_upload_recovers_even_after_dashboard_refresh(self):
        upload = self.dest.upload
        def interrupt(path):
            receipt = upload(path)
            if path.name == self.names[1]:
                raise OSError("Readback interrupted")
            return receipt
        with patch.object(self.dest, "upload", side_effect=interrupt):
            with self.assertRaises(OSError):
                self.run_job()
        (self.root / "data/clips.json").write_text("[]")
        self.assertEqual(self.run_job({"keys": self.keys[::-1]}), self.names[:3])
        self.assertEqual(self.dest.names(), set(self.names[:3]))
        self.assertEqual(self.render.call_count, 3)
        self.assertFalse(list(self.work.rglob("pending.json")))

    def test_failed_verification_is_never_treated_as_success(self):
        with patch.object(self.dest, "upload", side_effect=OSError("connection lost")):
            with self.assertRaises(OSError):
                self.run_job()
        (self.root / self.names[0]).write_text("truncated")
        with self.assertRaises(FileExistsError):
            self.run_job()
        self.assertEqual(self.dest.names(), {self.names[0]})
        self.assertEqual(self.fetch.call_count, 1)

    def test_quick_push_does_not_silently_finish_custom_edits(self):
        with patch.object(self.dest, "upload", side_effect=OSError("offline")):
            with self.assertRaises(OSError):
                self.run_job()
        self.assertEqual(self.run_job(dict(self.settings, preset="makeanime")), [])
        self.assertEqual(self.dest.names(), set())
        self.assertEqual(self.run_job(), self.names[:3])

    def test_no_matches_does_not_broaden_selection(self):
        with self.assertRaises(ValueError):
            self.run_job({"keys": []})
        self.fetch.assert_not_called()

    def test_link_and_caption_rules(self):
        self.assertEqual(batch.caption_for({"text": "none"}, 1), "")
        self.assertEqual(batch.caption_for({"texts": [" ", "hello"]}, 4), "hello")
        self.assertEqual(batch.caption_for({}, 5), "makeanime.app")
        legacy = {"texts": ["Wait for it", "Who wins this?", "Final round"]}
        self.assertEqual(batch.caption_for(legacy, 1), "makeanime.app")
        clip = dict(self.clips[0], u="file:///tmp/unknown")
        self.assertEqual(dashboard_video.source(clip), "https://www.instagram.com/reel/DemoClip0/")
        with self.assertRaises(ValueError):
            dashboard_video.source(dict(clip, id="../wrong"))

    def test_download_requires_original_sound_and_checks_duration(self):
        def fetch(args, **kwargs):
            self.assertIn("+ba", args[args.index("--format")+1])
            self.assertIn("!track", args[args.index("--match-filter")+1])
            Path(args[args.index("--output")+1]).write_bytes(b"media")
            return subprocess.CompletedProcess(args, 0)
        with patch.object(dashboard_video.subprocess, "run", side_effect=fetch), \
                patch.object(dashboard_video, "probe") as probe, \
                patch.object(dashboard_video, "loudness") as level:
            for available, seconds, db in [(False, 5, -20), (True, 1, -15), (True, 5, -70)]:
                probe.return_value = (720, 1280, seconds, available)
                level.return_value = db
                with self.assertRaises(ValueError):
                    dashboard_video.download(self.clips[0], self.work)
                self.assertFalse(list(self.work.glob("*.mp4")))
            level.return_value = -15
            self.assertTrue(dashboard_video.download(self.clips[0], self.work).is_file())

    def test_invalid_song_or_path_cannot_start_a_batch(self):
        for key in ("../settings", "e" * 64, "https://example.com/music"):
            with self.assertRaises(ValueError):
                self.run_job({"songId": key})
        self.fetch.assert_not_called()

    def test_silent_export_is_never_sent(self):
        with patch.object(batch, "probe", return_value=(1080, 1920, 5, False)):
            self.assertEqual(self.run_job(), [])
        self.assertEqual(self.dest.names(), set())

    def test_pending_publication_requires_explicit_resume_of_this_exact_queue(self):
        self.dest.publishes = True
        song = b"background"
        song_id = hashlib.sha256(song).hexdigest()
        (self.work / "songs").mkdir(parents=True)
        (self.work / "songs" / song_id).write_bytes(song)
        quick = dict(self.settings, preset="makeanime", songId=song_id)
        with patch.object(self.dest, "upload", side_effect=OSError("Temporary failure")):
            with self.assertRaises(OSError):
                self.run_job(quick)
        pending = batch.pending_publication(self.dest, work_root=self.work)
        self.assertEqual((pending["next"], pending["count"]), (self.keys[0], 3))
        for settings in (quick, dict(quick, keys=self.keys[::-1]), {"resumeId": "stale"}):
            with self.assertRaises(batch.PostBridgeError):
                self.run_job(settings)
        self.assertEqual(self.dest.names(), set())
        resume = {"resumeId": pending["id"]}
        self.assertEqual(self.run_job(resume), self.names[:3])
        self.assertIsNone(batch.pending_publication(self.dest, work_root=self.work))
        with self.assertRaises(batch.PostBridgeError):
            self.run_job(resume)
        self.assertEqual(self.dest.names(), set(self.names[:3]))

    def test_missing_music_stops_publication_before_download(self):
        self.dest.publishes = True
        with self.assertRaisesRegex(batch.PostBridgeError, "background track"):
            self.run_job()
        self.fetch.assert_not_called()
