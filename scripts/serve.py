"""Run the website on this computer, using .data/ instead of AWS.

    ./scripts/serve.sh
        Test mode: sign-in is skipped.
    GOOGLE_CLIENT_ID=xxx.apps.googleusercontent.com ./scripts/serve.sh
        Real Google sign-in, for any account. ADMIN_EMAILS=you@gmail.com keeps the Dashboard to you.

Then open http://localhost:8000 (Google sign-in needs "localhost", not 127.0.0.1).
"""
import base64
import os
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
REAL_SIGN_IN = bool(os.environ.get("GOOGLE_CLIENT_ID"))
if REAL_SIGN_IN:
    os.environ.pop("DEV_USER", None)
else:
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
        data = base64.b64decode(result["body"]) if result.get("isBase64Encoded") else result["body"].encode()
        self.send_response(result["statusCode"])
        for key, value in result["headers"].items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def end_headers(self):
        # Google sign-in on plain-http localhost needs this (Google's setup guide).
        self.send_header("Referrer-Policy", "no-referrer-when-downgrade")
        self.send_header("Cache-Control", "no-cache")  # always check for edited files
        super().end_headers()

    def do_GET(self):
        if self.path.startswith("/api/"):
            return self.api("GET")
        return super().do_GET()

    def do_PUT(self):
        return self.api("PUT")

    def do_POST(self):
        return self.api("POST")

    def do_DELETE(self):
        return self.api("DELETE")


if not (ROOT / ".data" / "events.json").exists():
    sys.exit("No events yet. Run ./run.sh sync first.")


def restart_on_change():
    """Start afresh when the Python code changes, so it never runs out of step
    with config.toml. Waits while any file is half-written or has a mistake."""
    files = lambda: [*(ROOT / "social_calendar").rglob("*.py"), Path(__file__).resolve()]
    stamp = lambda: {f: f.stat().st_mtime_ns for f in files()}
    seen = stamp()
    while True:
        time.sleep(1)
        try:
            now = stamp()
            if now == seen:
                continue
            seen = now
            for f in now:
                compile(f.read_text(), str(f), "exec")
        except (OSError, SyntaxError):
            continue
        print("Code changed; restarting.", flush=True)
        os.execv(sys.executable, [sys.executable, *sys.argv])


PORT = int(os.environ.get("PORT", "8000"))
mode = "real Google sign-in" if REAL_SIGN_IN else "test mode: no sign-in"
print(f"Open http://localhost:{PORT}  ({mode})", flush=True)
threading.Thread(target=restart_on_change, daemon=True).start()
ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
