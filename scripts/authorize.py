"""One-time Google sign-in. Usage: authorize.py path/to/client_secret.json"""
import base64
import hashlib
import json
import secrets
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from social_calendar.google import SCOPE, TOKEN_URL  # noqa: E402
from social_calendar.http import fetch_json  # noqa: E402
from social_calendar.store import LocalStore  # noqa: E402

if len(sys.argv) != 2:
    sys.exit(__doc__)
client = json.loads(Path(sys.argv[1]).expanduser().read_text()).get("installed")
if not client:
    sys.exit("That file isn't for a 'Desktop app' client. Create one of that type.")

answer = {}


class Callback(BaseHTTPRequestHandler):
    def do_GET(self):
        query = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        if "code" in query or "error" in query:
            answer.update(query)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Done. You can close this tab.")

    def log_message(self, *args):
        pass


server = HTTPServer(("127.0.0.1", 0), Callback)
redirect = f"http://127.0.0.1:{server.server_port}"
state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(64)
challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
    {
        "client_id": client["client_id"],
        "redirect_uri": redirect,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
        "code_challenge": challenge.decode(),
        "code_challenge_method": "S256",
    }
)
print("Opening Google sign-in. If nothing opens, visit:\n" + url)
webbrowser.open(url)
while not answer:
    server.handle_request()
if answer.get("state") != state or "code" not in answer:
    sys.exit(f"Sign-in failed: {answer.get('error', 'unexpected response')}")

login = {"client_id": client["client_id"], "client_secret": client["client_secret"]}
form = {
    **login,
    "code": answer["code"],
    "code_verifier": verifier,
    "redirect_uri": redirect,
    "grant_type": "authorization_code",
}
token = fetch_json(TOKEN_URL, method="POST", data=urlencode(form).encode())
LocalStore().write("google", {**login, "refresh_token": token["refresh_token"]})
print("Signed in. Saved to .secrets/google.json")
