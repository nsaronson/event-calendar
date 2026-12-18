"""Run the website on this computer, using .data/ instead of AWS, with sign-in skipped.

Usage: ./scripts/serve.sh   then open http://127.0.0.1:8000
"""
import os
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DEV_USER", "me@localhost")
os.environ.pop("EVENTS_TABLE", None)
os.environ.pop("FLAGS_TABLE", None)
from social_calendar.api import route  # noqa: E402


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / "site"), **kwargs)

    def api(self, method):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode() if length else ""
        result = route(method, self.path.split("?")[0], dict(self.headers), body)
        data = result["body"].encode()
        self.send_response(result["statusCode"])
        for key, value in result["headers"].items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.startswith("/api/"):
            return self.api("GET")
        return super().do_GET()

    def do_PUT(self):
        return self.api("PUT")


if not (ROOT / ".data" / "events.json").exists():
    sys.exit("No events yet. Run ./run.sh sync first.")
print("Open http://127.0.0.1:8000  (local test mode: no sign-in)")
ThreadingHTTPServer(("127.0.0.1", 8000), Handler).serve_forever()
