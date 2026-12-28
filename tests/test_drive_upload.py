"""Offline tests for Drive folder selection, deduplication and verification."""

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import drive_upload


class DriveTests(unittest.TestCase):
    def setUp(self):
        client = patch.object(drive_upload, "_drive_files")
        self.files = client.start().return_value
        self.addCleanup(client.stop)
        media = patch.object(drive_upload, "_media", side_effect=lambda stream: stream.read())
        media.start()
        self.addCleanup(media.stop)
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "today's.mp4"
        self.path.write_bytes(b"demo")
        self.get = self.files.get.return_value.execute
        self.get.return_value = {"capabilities": {"canAddChildren": True}}
        self.drive = drive_upload.DriveFolder("my-folder")
        self.get.return_value = {
            "name": self.path.name, "size": "4", "parents": ["my-folder"],
            "sha256Checksum": hashlib.sha256(b"demo").hexdigest(), "webViewLink": "view",
        }
        self.list_pages = self.files.list.return_value.execute
        self.list_pages.return_value = {"files": []}
        self.upload_chunk = self.files.create.return_value.next_chunk
        self.upload_chunk.side_effect = [(object(), None), (None, {"id": "new-file"})]

    def test_read_only_or_deleted_folder(self):
        for item in ({"capabilities": {"canAddChildren": False}},
                     {"capabilities": {"canAddChildren": True}, "trashed": True}):
            self.get.return_value = item
            with self.assertRaises(RuntimeError):
                drive_upload.DriveFolder("no-write")
        self.files.create.assert_not_called()

    def test_paginated_names(self):
        self.list_pages.side_effect = [
            {"files": [{"name": "a.mp4"}], "nextPageToken": "page2"},
            {"files": [{"name": "b.mp4"}]},
        ]
        self.assertEqual(self.drive.names(), {"a.mp4", "b.mp4"})
        self.assertEqual(self.files.list.call_args.kwargs["pageToken"], "page2")
        self.assertIn("'my-folder' in parents and trashed=false", self.files.list.call_args.kwargs["q"])

    def test_upload_then_retry(self):
        self.assertEqual(self.drive.upload(self.path), "view")
        self.assertEqual(self.files.get.call_args.kwargs["fileId"], "new-file")
        self.assertEqual(self.upload_chunk.call_count, 2)
        self.assertIn(r"name='today\'s.mp4'", self.files.list.call_args.kwargs["q"])
        args = self.files.create.call_args.kwargs
        self.assertEqual(args["body"], {"name": self.path.name, "parents": ["my-folder"]})
        self.assertEqual(args["media_body"], b"demo")
        self.list_pages.return_value = {"files": [{"name": self.path.name, "id": "new-file"}]}
        self.assertEqual(self.drive.upload(self.path), "view")
        self.files.create.assert_called_once()

    def test_wrong_file_is_never_replaced(self):
        self.list_pages.return_value = {"files": [{"name": self.path.name, "id": "old-file"}]}
        self.get.return_value["sha256Checksum"] = "different"
        with self.assertRaisesRegex(RuntimeError, "verify"):
            self.drive.upload(self.path)
        self.files.create.assert_not_called()
        self.files.update.assert_not_called()

    def test_truncated_upload(self):
        self.get.return_value["size"] = "2"
        with self.assertRaisesRegex(RuntimeError, "verify"):
            self.drive.upload(self.path)
        self.assertEqual(self.path.read_bytes(), b"demo")

    def test_incomplete_search_stops_upload(self):
        self.list_pages.return_value = {"incompleteSearch": True}
        with self.assertRaisesRegex(RuntimeError, "incomplete"):
            self.drive.upload(self.path)
        self.files.create.assert_not_called()
