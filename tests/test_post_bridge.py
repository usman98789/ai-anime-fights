"""Contract tests. All API and storage traffic is intercepted, even on failures."""
import contextlib
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import requests

from tools import batch
from tools.post_bridge import API, HANDLE, PostBridge, PostBridgeError, read_key

ACCOUNT = {"id": 25, "platform": "instagram", "username": "@KiteMakesGames", "needs_reconnect": False}
SIGNED = "https://uploads.example.com/video?token=private"
REEL = "https://www.instagram.com/reel/ABC-123/"
DRAFT = {"id": "post-1", "social_accounts": [25], "is_draft": True, "status": "scheduled"}
PROCESSING = dict(DRAFT, status="processing", is_draft=False)
POSTED = dict(PROCESSING, status="posted")
SUCCESS = {"post_id": "post-1", "social_account_id": 25, "success": True,
           "platform_data": {"url": REEL + "?utm_source=ignore"}}


def response(data, code=200):
    return Mock(status_code=code, json=Mock(return_value=data))


class PostBridgeTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "fight-igExample1.mp4"
        self.file.write_bytes(b"example")
        self.receipts = self.root / "receipts"
        self.api = self.stub("tools.post_bridge.requests.request")
        self.put = self.stub("tools.post_bridge.requests.put")
        self.sleep = self.stub("tools.post_bridge.time.sleep")
        self.api.return_value = response({"data": [ACCOUNT]})
        self.put.return_value = response({})

    def stub(self, name):
        p = patch(name)
        self.addCleanup(p.stop)
        return p.start()

    def worker(self):
        return PostBridge("test-key", self.receipts)

    def posting(self, *after):
        self.api.side_effect = [
            response({"data": [dict(ACCOUNT, id=99, username="another"), ACCOUNT]}),
            response({"media_id": "media-1", "upload_url": SIGNED}, 201),
            response(DRAFT), response({"data": [ACCOUNT]}), *after
        ]
        return self.worker()

    def test_pagination_and_no_credential_forwarding_to_next_url(self):
        self.api.side_effect = [
            response({"data": [dict(ACCOUNT, platform="facebook")],
                      "meta": {"total": 2, "next": "https://untrusted.example.org"}}),
            response({"data": [ACCOUNT], "meta": {"total": 2, "next": None}}),
        ]
        self.assertEqual(self.worker().account, 25)
        call = self.api.call_args
        self.assertEqual(call.args, ("GET", API + "/social-accounts"))
        self.assertEqual(call.kwargs["params"]["offset"], 1)

    def test_missing_ambiguous_stale_and_invalid_account_fail_closed(self):
        for rows in ([], [dict(ACCOUNT, username=HANDLE + "2")], [ACCOUNT, ACCOUNT],
                     [dict(ACCOUNT, needs_reconnect=True)], [dict(ACCOUNT, id=None)],
                     [dict(ACCOUNT, platform="tiktok")]):
            self.api.return_value = response({"data": rows})
            with self.assertRaises(PostBridgeError):
                self.worker()
        self.put.assert_not_called()

    def test_signed_upload_single_recipient_confirmation_and_restart(self):
        client = self.posting(response(PROCESSING), response(POSTED), response({"data": [SUCCESS]}))

        def storage(url, **kwargs):
            self.assertEqual(url, SIGNED)
            self.assertEqual(kwargs["headers"], {"Content-Type": "video/mp4"})
            self.assertFalse(kwargs["allow_redirects"])
            self.assertEqual(kwargs["data"].read(), self.file.read_bytes())
            return response({}, 204)
        self.put.side_effect = storage
        self.assertEqual(client.upload(self.file), REEL)
        self.assertEqual(client.names(), {self.file.name})
        self.assertEqual(client.upload(self.file), REEL)
        self.put.assert_called_once()
        calls = self.api.call_args_list
        for call in calls:
            self.assertTrue(call.args[1].startswith(API + "/"))
            self.assertFalse(call.kwargs["allow_redirects"])
            self.assertEqual(call.kwargs["headers"], {"Authorization": "Bearer test-key"})
        self.assertEqual(calls[1].args, ("POST", API + "/media/create-upload-url"))
        self.assertEqual(calls[1].kwargs["json"],
                         {"name": self.file.name, "mime_type": "video/mp4", "size_bytes": 7})
        self.assertEqual(calls[2].args, ("POST", API + "/posts"))
        self.assertEqual(calls[2].kwargs["json"],
                         {"caption": "makeanime.app", "media": ["media-1"], "social_accounts": [25], "is_draft": True})
        self.assertEqual(calls[4].args, ("PATCH", API + "/posts/post-1"))
        self.assertEqual(calls[4].kwargs["json"], dict(calls[2].kwargs["json"], scheduled_at=None, is_draft=False))
        self.assertEqual(calls[-1].kwargs["params"], {"post_id": "post-1", "platform": "instagram"})
        saved = next(self.receipts.glob("*.json")).read_text()
        self.assertNotIn("private", saved)
        self.assertNotIn("test-key", saved)

    def test_lost_publish_response_resumes_by_id_without_second_post(self):
        client = self.posting(requests.Timeout(SIGNED))
        with self.assertRaises(PostBridgeError) as error:
            client.upload(self.file)
        self.assertNotIn(SIGNED, str(error.exception))
        self.assertFalse(client.names())
        self.api.reset_mock()
        self.api.side_effect = [response({"data": [ACCOUNT]}), response(POSTED), response({"data": [SUCCESS]})]
        self.assertEqual(self.worker().upload(self.file), REEL)
        self.assertTrue(all(c.args[0] == "GET" for c in self.api.call_args_list))
        self.put.assert_called_once()

    def test_changed_account_blocks_publication(self):
        client = self.worker()
        self.api.side_effect = [
            response({"media_id": "media-1", "upload_url": SIGNED}), response(DRAFT),
            response({"data": [dict(ACCOUNT, id=101)]}),
        ]
        with self.assertRaisesRegex(PostBridgeError, "changed"):
            client.upload(self.file)
        self.assertFalse(any(c.args[0] == "PATCH" for c in self.api.call_args_list))
        self.assertFalse(client.names())

    def test_only_verified_success_for_this_account_and_post_counts(self):
        client = self.posting(response(POSTED), response({"data": [dict(SUCCESS, social_account_id=7),
                                                                  dict(SUCCESS, post_id="unrelated")]}))
        with patch("tools.post_bridge.time.monotonic", side_effect=[0, 301]):
            with self.assertRaisesRegex(PostBridgeError, "waiting"):
                client.upload(self.file)
        self.assertFalse(client.names())
        self.api.side_effect = [response(POSTED), response({"data": [dict(SUCCESS, success=False)]})]
        with self.assertRaisesRegex(PostBridgeError, "did not confirm"):
            client.upload(self.file)
        self.assertFalse(client.names())

    def test_no_signed_url_in_status_or_errors(self):
        client = self.posting(response(POSTED), response({"data": [dict(SUCCESS, platform_data={"url": SIGNED})]}))
        self.assertEqual(client.upload(self.file), "Post Bridge post-1")
        self.assertNotIn("private", next(self.receipts.glob("*.json")).read_text())

    def test_storage_or_account_failure_never_creates_a_post(self):
        for url in ["http://example.org", SIGNED]:
            client = self.worker()
            self.api.return_value = response({"media_id": "media-1", "upload_url": url})
            self.put.side_effect = requests.ConnectionError(SIGNED)
            with self.assertRaises(PostBridgeError) as error:
                client.upload(self.file)
            self.assertNotIn("private", str(error.exception))
            self.api.return_value = response({"data": [ACCOUNT]})
        self.put.assert_called_once()
        self.assertTrue(all(c.args[1] != API + "/posts" for c in self.api.call_args_list))
        self.api.return_value = response({"error": "test-key"}, 403)
        with self.assertRaisesRegex(PostBridgeError, "denied"):
            self.worker()

    def test_terminal_check_is_read_only_and_removes_key_from_child_environment(self):
        with patch.dict(os.environ, POST_BRIDGE_API_KEY="test-key"), patch("sys.argv", ["batch", "--check"]), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(batch.main(), 0)
            self.assertNotIn("POST_BRIDGE_API_KEY", os.environ)
            self.assertNotIn("test-key", output.getvalue())
            self.assertIn("@" + HANDLE, output.getvalue())
        self.api.assert_called_once()
        self.assertEqual(self.api.call_args.args[0], "GET")
        with patch.dict(os.environ, clear=True), patch("sys.stdin.isatty", return_value=False):
            with self.assertRaises(PostBridgeError):
                read_key()

    def test_old_commands_never_publish(self):
        with patch.dict(os.environ, DRIVE_FOLDER_ID="old"), contextlib.redirect_stderr(io.StringIO()):
            for flags in [[], ["--drive-dir", "."], ["--drive-folder", "old"], ["--settings", "old.json"],
                          ["--publish", "--serve"], ["--render-only", ".", "--publish"]]:
                with patch("sys.argv", ["batch", *flags]), self.assertRaises(SystemExit):
                    batch.main()
        self.api.assert_not_called()
        self.put.assert_not_called()

    def test_interrupted_draft_with_new_overrides_is_never_published(self):
        client = self.posting(requests.Timeout())
        with self.assertRaises(PostBridgeError):
            client.upload(self.file)
        self.api.reset_mock()
        self.api.side_effect = [response(dict(DRAFT, platform_configurations={"instagram": {"placement": "story"}}))]
        with self.assertRaisesRegex(PostBridgeError, "settings changed"):
            client.upload(self.file)
        self.assertEqual([c.args[0] for c in self.api.call_args_list], ["GET"])
        self.assertFalse(client.names())
