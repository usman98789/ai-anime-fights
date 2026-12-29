"""Loopback dashboard. Post Bridge credentials and downloads stay on the worker."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import re
import sys
import subprocess
from threading import Lock, Thread
from urllib.parse import urlsplit
import webbrowser

from .batch import ROOT, SONG_LIMIT, cache_song, caption_for, pending_publication, resolve_song, run_batch
from .fightedit import BRAND
from .post_bridge import HANDLE, PERMALINK, PostBridgeError


def dashboard(destination, local=False, port=8715, song_id=None):
    lock = Lock()
    state = {"local": local, "account": None if local else HANDLE, "defaultSong": bool(song_id),
             "running": False, "message": "", "saved": [], "results": []}

    def pending():
        # Only advertise an interrupted publication when the worker is idle.
        if local or state["running"]:
            return None
        try:
            return pending_publication(destination)
        except (OSError, ValueError, LookupError, TypeError) as error:
            # Never interpret an unreadable journal as permission to start over.
            raise PostBridgeError("Could not check the pending publication.") from error

    def report(message):
        print(message, flush=True)
        with lock:
            label, _, receipt = message.partition(" · ")
            result = re.fullmatch(r"(Published|Saved) (fight-[\w-]+\.mp4)", label)
            if result:
                action, name = result.groups()
                link = not local and action == "Published" and PERMALINK.fullmatch(receipt)
                state["saved"].append(name)
                state["results"].append({"name": name, "url": receipt if link else None})
            else:
                state["message"] = message

    def work(settings):
        try:
            run_batch(destination, settings, report)
        except PostBridgeError as error:
            report(str(error))
        except Exception as error:
            print(error, file=sys.stderr)
            report("Batch stopped. Check the terminal for details.")
        finally:
            with lock:
                state["running"] = False

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def valid_host(self):
            return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

        def respond(self, data, mime="application/json", status=200):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if not self.valid_host():
                return self.send_error(403)
            path = urlsplit(self.path).path
            if path == "/api/batch":
                try:
                    with lock:
                        data = json.dumps(dict(state, pending=pending())).encode()
                except PostBridgeError:
                    return self.respond(b'{"error":"Could not check the pending publication."}', status=500)
                return self.respond(data)
            # Only public assets. Never serve .git, settings, keys or local renders.
            if path == "/":
                path = "/index.html"
            if not re.fullmatch(r"/(index\.html|studio\.css|(auto|studio|batch)\.js|data/(clips|meta)\.json|tools/fonts/dela\.ttf|t/[\w-]+\.webp)", path):
                return self.send_error(404)
            file = ROOT / path[1:]
            if not file.is_file() or not file.resolve().is_relative_to(ROOT):
                return self.send_error(404)
            self.respond(file.read_bytes(), mimetypes.guess_type(path)[0] or "application/octet-stream")

        def start_batch(self, body):
            if not isinstance(body, dict):
                raise ValueError
            # A tab opened with an older Drive-only UI must never start a
            # publication. The destination always comes from the worker.
            if not local and body.get("publishTo") != HANDLE:
                return self.respond(b'{"error":"Confirm the Instagram account before publishing."}', status=403)
            with lock:
                if state["running"]:
                    return self.respond(b'{"error":"A batch is already running."}', status=409)
                previous = pending()
                if previous or "resumeId" in body:
                    if not previous or body.get("resumeId") != previous["id"]:
                        return self.respond(b'{"error":"Refresh and confirm the pending batch."}', status=409)
                    # Resume only the saved journal. Never mix in new filters or a different track.
                    settings = {"resumeId": previous["id"]}
                else:
                    keys = body.get("keys")
                    if not isinstance(keys, list) or not keys or not all(isinstance(k, str) and k.strip() for k in keys):
                        raise ValueError
                    quick = body.get("preset") == "makeanime"
                    if quick:
                        # The quick preset prefers the worker's private track.
                        settings = {"preset": "makeanime", "keys": keys, "texts": [BRAND], "text": BRAND,
                                    "songId": song_id or body.get("songId")}
                    elif body.get("preset") is None:
                        settings = {k: body[k] for k in ("keys", "texts", "text", "songId") if k in body}
                        caption_for(settings, 0)
                        if song_id and not settings.get("songId"):
                            settings["songId"] = song_id
                    else:
                        raise ValueError
                    if (quick or not local) and not settings.get("songId"):
                        return self.respond(b'{"error":"Select a background song first."}', status=422)
                    resolve_song(settings, ROOT / ".batch" / "songs")
                state.update(running=True, message="Checking the destination…", saved=[], results=[])
            Thread(target=work, args=(settings,), daemon=True).start()
            self.respond(b'{"accepted":true}', status=202)

        def do_POST(self):
            if (not self.valid_host() or self.path not in {"/api/batch", "/api/batch-song"}
                    or self.headers.get("Origin") != "http://" + self.headers["Host"]):
                return self.send_error(403)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                mime = self.headers.get_content_type()
                if self.path == "/api/batch-song":
                    if mime != "application/octet-stream" or not 0 < length <= SONG_LIMIT:
                        raise ValueError
                    track = cache_song(self.rfile.read(length), ROOT / ".batch" / "songs")
                    return self.respond(json.dumps({"id": track}).encode())
                if mime != "application/json" or not 0 < length <= 100_000:
                    raise ValueError
                return self.start_batch(json.loads(self.rfile.read(length)))
            except (ValueError, subprocess.SubprocessError):
                return self.send_error(400)
            except (OSError, PostBridgeError):
                return self.respond(b'{"error":"Could not start the batch. Check the worker."}', status=500)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(destination, local=False, song_id=None):
    with dashboard(destination, local, song_id=song_id) as server:
        url = f"http://127.0.0.1:{server.server_port}/#clips"
        print(f"Open {url} and keep this terminal running.", flush=True)
        webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
