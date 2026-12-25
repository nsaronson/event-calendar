"""Sessions, and the calendar feed that goes with one."""
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from social_calendar import api
from social_calendar.model import Event, SourceResult, TZ
from social_calendar.storage.events import LocalStore, save
from social_calendar.storage.flags import LocalFlags
from social_calendar.website import auth

KEY = b"test-secret"
CONFIG = {"categories": {"comedy": {"name": "Comedy"}, "trivia": {"name": "Trivia"}}, "sources": {}}


class SessionTest(unittest.TestCase):
    def test_round_trip_expiry_tamper_and_revocation(self):
        token, expires = auth.make_session("me@x.com", "Me", KEY, now=1000)
        self.assertEqual(auth.read_session(token, KEY, {"me@x.com"}, now=2000), "me@x.com")
        self.assertEqual(expires, 1000 + 30 * 86400)
        with self.assertRaises(auth.AuthError):
            auth.read_session(token, KEY, {"me@x.com"}, now=expires + 1)
        with self.assertRaises(auth.AuthError):
            auth.read_session(token, b"other", {"me@x.com"}, now=2000)
        with self.assertRaises(auth.AuthError):  # removed from the allowed list
            auth.read_session(token, KEY, {"you@x.com"}, now=2000)
        forged = token.replace(token.split(".")[1], auth._b64e(b'{"e":"you@x.com","n":"Y","x":9999999999}'))
        with self.assertRaises(auth.AuthError):
            auth.read_session(forged, KEY, {"you@x.com"}, now=2000)

    def test_feed_tokens(self):
        token = auth.feed_token("me@x.com", 2, KEY)
        self.assertEqual(auth.read_feed_token(token, KEY), ("me@x.com", 2))
        with self.assertRaises(auth.AuthError):
            auth.read_feed_token(token[:-2] + "xx", KEY)


class SiteTest(unittest.TestCase):
    """Sessions and the calendar feed, through the API."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.events = LocalStore(Path(self.dir.name) / "e.json")
        self.flags = LocalFlags(Path(self.dir.name) / "f.json")
        soon = (datetime.now(TZ) + timedelta(days=2)).replace(hour=20, minute=0, second=0, microsecond=0)
        self.show = Event("club", "1", "Big Show", soon, "Club, 1 Main St", "https://e.com/1", category="comedy")
        save(self.events, CONFIG, [SourceResult("club", [self.show])], datetime.now(timezone.utc))
        self.env = patch.dict(os.environ, {"GOOGLE_CLIENT_ID": "app", "ALLOWED_EMAILS": "me@x.com,pal@x.com",
                                           "SESSION_SECRET": "s", "AWS_LAMBDA_FUNCTION_NAME": "f"})
        self.env.start()
        os.environ.pop("DEV_USER", None)
        auth._secret = None

    def tearDown(self):
        self.env.stop()
        auth._secret = None
        self.dir.cleanup()

    def call(self, method, path, body=None, token=None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        result = api.route(method, path, headers, json.dumps(body) if body is not None else "",
                           events=self.events, flags=self.flags)
        try:
            return result["statusCode"], json.loads(result["body"])
        except ValueError:
            return result["statusCode"], result["body"]

    def login(self, email, name):
        with patch.object(auth, "verify_claims", lambda *a, **k: {"email": email, "name": name}):
            status, data = self.call("POST", "/api/session", token="google-token")
        self.assertEqual(status, 200)
        return data["session"]

    def test_login_lasts_and_feed_follows_changes(self):
        me = self.login("me@x.com", "Me")
        self.assertEqual(self.call("GET", "/api/events", token="junk")[0], 401)
        status, data = self.call("GET", "/api/events", token=me)
        self.assertEqual((status, data["user"]), (200, "me@x.com"))
        self.call("PUT", f"/api/flags/{self.show.key}", {"star": True}, token=me)
        status, body = self.call("GET", data["feed"])
        self.assertEqual(status, 200)
        self.assertIn("SUMMARY:Big Show", body)
        self.assertNotIn("CANCELLED", body)
        # the venue stops listing it: the feed marks it cancelled
        save(self.events, CONFIG, [SourceResult("club", [])], datetime.now(timezone.utc))
        self.assertIn("STATUS:CANCELLED", self.call("GET", data["feed"])[1])
        # a new link retires the old one
        new = self.call("PUT", "/api/profile", {"new_feed_link": True}, token=me)[1]["feed"]
        self.assertEqual(self.call("GET", data["feed"])[0], 404)
        self.assertEqual(self.call("GET", new)[0], 200)
