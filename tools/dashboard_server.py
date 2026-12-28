"""Optional loopback dashboard. Drive credentials and downloads stay outside the site."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import re
import sys
import subprocess
from threading import Lock, Thread
from urllib.parse import urlsplit
import webbrowser

from .batch import ROOT, SONG_LIMIT, cache_song, resolve_song, run_batch


def dashboard(destination, local=False, port=8715, song_id=None):
    lock = Lock()
    state = {"local": local, "running": False, "message": "", "saved": []}

    def report(message):
        print(message, flush=True)
        with lock:
            if message.startswith("Saved "):
                state["saved"].append(message.split(" · ")[0].removeprefix("Saved "))
            else:
                state["message"] = message

    def work(settings):
        try:
            run_batch(destination, settings, report)
        except Exception as error:
            print(error, file=sys.stderr)
            report("Batch stopped. Check the terminal, then retry to resume.")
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
                with lock:
                    data = json.dumps(state).encode()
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
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict) or not body.get("keys"):
                    raise ValueError
                if song_id and not body.get("songId"):
                    body["songId"] = song_id
                resolve_song(body, ROOT / ".batch" / "songs")
            except (ValueError, subprocess.SubprocessError):
                return self.send_error(400)
            with lock:
                if state["running"]:
                    return self.send_error(409)
                state.update(running=True, message="Checking the destination…", saved=[])
            Thread(target=work, args=(body,), daemon=True).start()
            self.respond(b'{"accepted":true}', status=202)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(destination, local=False, song_id=None):
    with dashboard(destination, local, song_id=song_id) as server:
        url = f"http://127.0.0.1:{server.server_port}/#auto"
        print(f"Open {url} and keep this terminal running.", flush=True)
        webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
