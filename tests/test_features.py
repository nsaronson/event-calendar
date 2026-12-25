import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from social_calendar import api, auth, health, notify
from social_calendar.collect import Deduper, merge_duplicates, turn
from social_calendar.events import LocalStore, save
from social_calendar.flags import LocalFlags
from social_calendar.model import TZ, Event, SourceResult

CONFIG = {"categories": {"comedy": {"name": "Comedy"}, "trivia": {"name": "Trivia"}}, "sources": {}}
KEY = b"test-secret"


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



class GuardTest(unittest.TestCase):
    def test_sudden_drop_held_then_accepted(self):
        with tempfile.TemporaryDirectory() as folder:
            flags = LocalFlags(Path(folder) / "f.json")
            config = {"sources": {"club": {}}}
            now = datetime.now(timezone.utc)
            shows = [Event("club", str(i), "S", now + timedelta(days=1), "v", "u") for i in range(40)]
            for _ in range(3):
                health.record([SourceResult("club", list(shows))], flags, now, {})
            for day in range(3):
                result = SourceResult("club", shows[:5])
                held = health.guard([result], flags, config)
                health.record([result], flags, now, held)
                if day < 2:
                    self.assertIn("usually about 40", result.error)
                    self.assertEqual(result.events, [])
                else:  # third low day in a row: believed
                    self.assertTrue(result.ok)
            row = health.overview(flags, config)[0]
            self.assertEqual((row["status"], row["count"]), ("ok", 5))


class DuplicateTest(unittest.TestCase):
    def test_venue_listing_beats_listing_site(self):
        when = datetime(2027, 1, 12, 19, 30, tzinfo=TZ)
        own = Event("pub-site", "1", "Tuesday Trivia", when, "The Pub, 2 Elm St", "u1")
        listing = Event("trivia", "2", "Trivia at The Pub", when, "The Pub, 2 Elm St, Cambridge", "u2",
                        details="Hosted by Ponder")
        other = Event("trivia", "3", "Trivia at Other Bar", when, "Other Bar", "u3")
        config = {"sources": {"trivia": {"type": "trivianearme"}, "pub-site": {"type": "weekly"}}}
        results = [SourceResult("trivia", [listing, other]), SourceResult("pub-site", [own])]
        self.assertEqual(merge_duplicates(results, config), 1)
        self.assertEqual([e.uid for e in results[0].events], ["3"])
        self.assertEqual(own.details, "Hosted by Ponder")

    def test_backup_loses_to_eventbrite_and_beats_listing_sites(self):
        config = {"sources": {"cal": {"type": "aeronaut", "backup": True}, "trivia": {"type": "trivianearme"}, "tickets": {"type": "eventbrite"}}}
        drag, quiz = datetime(2027, 2, 10, 20, tzinfo=TZ), datetime(2027, 2, 9, 20, tzinfo=TZ)
        place = "Aeronaut Brewing Company, 14 Tyler St"

        def results():
            return [
                SourceResult("trivia", [Event("trivia", "1", "Trivia at Aeronaut Brewing Company", quiz, place, "https://t.test")]),
                SourceResult("cal", [Event("cal", "2", "Indie Trivia at Aeronaut", quiz, place, "https://a.test"),
                                     Event("cal", "3", "Glitter Valentine", drag, place, "https://www.eventbrite.com/e/5"),
                                     Event("cal", "4", "Drink and Draw", drag, place, "https://a.test")]),
                SourceResult("tickets", [Event("tickets", "5", "2027 Drag Nights", drag, "Aeronaut Brewing Co.", "https://www.eventbrite.com/e/6")]),
            ]

        whole, streamed, dedupe = results(), results(), Deduper()
        merge_duplicates(whole, config)
        for result in sorted(streamed, key=lambda r: turn(r, config)):  # as the sync does
            dedupe.add(result)
        for done in (whole, streamed):
            self.assertEqual([[e.uid for e in r.events] for r in done], [[], ["2", "4"], ["5"]])

    def test_neighbors_with_different_names_are_different_places(self):
        when = datetime(2027, 1, 12, 19, tzinfo=TZ)

        def open_mics():
            return [SourceResult("passim", [Event("passim", "1", "Open Mic", when, "Club Passim, 47 Palmer St, Cambridge, MA", "u", geo=(42.37428, -71.12005))]),
                    SourceResult("comedy", [Event("comedy", "2", "Free Comedy Open-Mic", when, "The Comedy Studio, 5 John F. Kennedy St, Cambridge, MA", "u", geo=(42.37334, -71.11964))])]

        self.assertEqual(merge_duplicates(open_mics(), {"sources": {}}), 0)
        for order in (1, -1):  # sources finish in any order
            dedupe = Deduper()
            self.assertEqual([dedupe.add(r) for r in open_mics()[::order]], [0, 0])

    def test_one_place_under_two_names(self):
        day, spot = datetime(2027, 1, 9, 9, 30, tzinfo=TZ), (42.39100, -71.10500)
        for here, there in (("Arts at the Armory, 191 Highland Ave", spot), ("191 Highland Avenue", spot)), \
                           (("Remnant Brewing, 2 Bow Market Way", spot), ("Remnant Brewing Satellite", (42.39190, -71.10500))):
            rows = [SourceResult(str(i), [Event(str(i), "1", "Winter Farmers Market", day, venue, "u", geo=geo)])
                    for i, (venue, geo) in enumerate((here, there))]
            self.assertEqual(merge_duplicates(rows, {"sources": {}}), 1)

    def test_different_shows_same_time_kept(self):
        when = datetime(2027, 1, 12, 20, tzinfo=TZ)
        a = Event("a", "1", "Leah Rudick", when, "Laugh Boston", "u")
        b = Event("b", "2", "Dirty Disney", when, "Laugh Boston", "u")
        results = [SourceResult("a", [a]), SourceResult("b", [b])]
        self.assertEqual(merge_duplicates(results, {"sources": {}}), 0)


class ChangeEmailTest(unittest.TestCase):
    def test_changes_reach_people_with_stars(self):
        with tempfile.TemporaryDirectory() as folder:
            store, flags = LocalStore(Path(folder) / "e.json"), LocalFlags(Path(folder) / "f.json")
            now = datetime.now(timezone.utc)
            start = (now + timedelta(days=3)).astimezone(TZ).replace(hour=19, minute=0, second=0, microsecond=0)
            show = Event("club", "1", "Show", start, "Club", "https://e.com", category="comedy")
            save(store, CONFIG, [SourceResult("club", [show])], now)
            flags.put("me@x.com", show.key, {"going": True})
            flags.put("quiet@x.com", show.key, {"star": True})
            flags.put("quiet@x.com", "profile", {"emails": False})
            moved = Event("club", "1", "Show", start + timedelta(hours=2), "Club", "https://e.com", category="comedy")
            changes = []
            save(store, CONFIG, [SourceResult("club", [moved])], now, changes=changes)
            self.assertEqual([c["kind"] for c in changes], ["changed"])
            sent = []
            ses = type("SES", (), {"send_email": lambda self, **k: sent.append(k)})()
            with patch.dict(os.environ, {"NOTIFY_FROM": "alerts@x.com"}):
                self.assertEqual(notify.send_all(changes, flags, ses=ses), 1)
            self.assertEqual(sent[0]["Destination"]["ToAddresses"], ["me@x.com"])
            body = sent[0]["Message"]["Body"]["Text"]["Data"]
            self.assertIn("[Going] Show", body)
            self.assertIn("7:00 PM -> ", body)
