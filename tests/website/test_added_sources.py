import json
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from social_calendar.website import added_sources
from social_calendar import api
from social_calendar.collecting.collect import load_config
from social_calendar.storage.events import LocalStore
from social_calendar.storage.flags import LocalFlags
from social_calendar.model import TZ

NOW = datetime.now(timezone.utc)
SOON = (NOW + timedelta(days=3)).astimezone(TZ).replace(hour=20, minute=0, second=0, microsecond=0)
LD_PAGE = (
    '<meta property="og:site_name" content="The Little Club">'
    '<script type="application/ld+json">'
    + json.dumps([{"@type": "MusicEvent", "name": "Band", "startDate": SOON.isoformat(), "url": "https://c.example/band"}])
    + "</script>"
)


def fake_fetch(pages):
    def fetch(url, limit=0, **_):
        if url not in pages:
            import urllib.error

            raise urllib.error.HTTPError(url, 404, "nope", {}, None)
        return url, pages[url]
    return fetch


class CheckTest(unittest.TestCase):
    def test_finds_schema_events(self):
        with patch.object(added_sources, "safe_fetch", fake_fetch({"https://c.example/shows": LD_PAGE})):
            found = added_sources.check("https://c.example/shows", NOW)
        self.assertEqual((found["ok"], found["type"], found["count"], found["name"]),
                         (True, "jsonld", 1, "The Little Club"))

    def test_respects_robots(self):
        pages = {"https://c.example/shows": LD_PAGE, "https://c.example/robots.txt": "User-agent: *\nDisallow: /"}
        with patch.object(added_sources, "safe_fetch", fake_fetch(pages)):
            found = added_sources.check("https://c.example/shows", NOW)
        self.assertFalse(found["ok"])
        self.assertIn("robots.txt", found["reason"])

    def test_nothing_readable_suggests_a_reminder(self):
        with patch.object(added_sources, "safe_fetch", fake_fetch({"https://c.example/": "<title>Club</title>"})):
            found = added_sources.check("https://c.example/", NOW)
        self.assertFalse(found["ok"])
        self.assertIn("reminder", found["reason"])

    def test_private_addresses_refused(self):
        for url in ("http://127.0.0.1/", "http://169.254.169.254/latest/", "file:///etc/passwd", "ftp://x.example/"):
            with self.assertRaises(added_sources.Unsafe):
                added_sources.check_address(url)


def fake_census(url):
    """The Census address lookup, finding every address in Somerville."""
    return {"result": {"addressMatches": [{"coordinates": {"x": -71.1, "y": 42.39}, "matchedAddress": "1 MAIN ST"}],
                       "geographies": {"County Subdivisions": [{"NAME": "Somerville city"}]}}}


class WebSourcesTest(unittest.TestCase):
    def setUp(self):
        census = patch("social_calendar.storage.places.fetch_json", fake_census)
        census.start()
        self.addCleanup(census.stop)
        self.dir = tempfile.TemporaryDirectory()
        self.flags = LocalFlags(Path(self.dir.name) / "f.json")
        self.events = LocalStore(Path(self.dir.name) / "e.json")
        self.env = patch.dict(os.environ, {"DEV_USER": "me@example.com"})
        self.env.start()
        os.environ.pop("AWS_LAMBDA_FUNCTION_NAME", None)

    def tearDown(self):
        self.env.stop()
        self.dir.cleanup()

    def call(self, method, path, body=None):
        result = api.route(method, path, {}, json.dumps(body) if body is not None else "",
                           events=self.events, flags=self.flags)
        return result["statusCode"], json.loads(result["body"])

    def test_add_collect_list_and_remove(self):
        pages = {"https://c.example/shows": LD_PAGE}
        with patch.object(added_sources, "safe_fetch", fake_fetch(pages)), \
                patch.object(added_sources, "check_address", lambda url: None), \
                patch("social_calendar.sources.formats.fetch", lambda url: LD_PAGE), \
                patch.object(api, "get_places", lambda: type("P", (), {"load": lambda s: {}, "save": lambda s, p: None})()):
            status, data = self.call("POST", "/api/sources", {
                "type": "jsonld", "url": "https://c.example/shows", "name": "The Little Club",
                "venue": "The Little Club, 1 Main St, Somerville, MA", "category": "music"})
        self.assertEqual((status, data["id"], data["collected"]), (200, "source:web-the-little-club", 1))
        self.assertEqual([e["title"] for e in self.call("GET", "/api/events")[1]["events"]], ["Band"])
        merged = added_sources.web_sources(self.flags, load_config())
        self.assertEqual(merged["web-the-little-club"]["type"], "jsonld")
        listed = self.call("GET", "/api/sources")[1]
        self.assertEqual([s["name"] for s in listed["sources"]], ["The Little Club"])
        self.assertIn("music", [c["key"] for c in listed["categories"]])
        self.assertEqual(self.call("DELETE", "/api/sources/source:web-the-little-club")[0], 200)
        self.assertEqual(self.call("GET", "/api/events")[1]["events"], [])  # its events are gone
        self.assertEqual(added_sources.web_sources(self.flags, load_config()), {})

    def test_edit_weekly_from_config(self):
        flags, places = self.flags, type("P", (), {"load": lambda s: {}, "save": lambda s, p: None})
        def mine():
            return [e for e in self.call("GET", "/api/events")[1]["events"] if e["source"] == "remnant-karaoke"]
        with patch.object(api, "get_places", places), patch.object(added_sources, "check_address", lambda url: None):
            row = next(h for h in self.call("GET", "/api/sources")[1]["hand"] if h["key"] == "remnant-karaoke")
            self.assertEqual((row["days"], row["edited"], row["built_in"]), ({"sunday": "20:00"}, False, True))
            change = {**row, "name": "Karaoke", "days": {"friday": "21:30", "sunday": "19:00"}, "price": "0"}
            status, data = self.call("PUT", "/api/hand/remnant-karaoke", change)
            self.assertEqual((status, data["error"], data["collected"] >= 4), (200, "", True))
            self.assertEqual({(e["title"], e["price"]) for e in mine()}, {("Karaoke", "0")})
            first = mine()[0]["start"][:10]
            self.call("PUT", "/api/hand/remnant-karaoke", {**change, "skip_dates": [first]})
            self.assertNotIn(first, [e["start"][:10] for e in mine()])
            # The daily update uses the edit too.
            source = added_sources.all_sources(flags, load_config())["remnant-karaoke"]
            self.assertEqual((source["title"], source["type"], source["horizon_days"], "weekday" in source),
                             ("Karaoke", "weekly", 21, False))
            for wrong in ({"name": ""}, {"days": {"someday": "20:00"}}, {"days": {}}, {"days": {"monday": "25:00"}}, {"price": "lots"},
                          {"from": "2027-02-01", "until": "2027-01-01"}, {"skip_dates": ["soon"]}, {"category": "nope"}):
                self.assertEqual(self.call("PUT", "/api/hand/remnant-karaoke", {**change, **wrong})[0], 400, wrong)
            # Removed, put back as edited, then as it was in config.toml.
            self.assertEqual(self.call("DELETE", "/api/hand/remnant-karaoke")[0], 200)
            self.assertEqual(mine(), [])
            self.assertNotIn("remnant-karaoke", added_sources.all_sources(flags, load_config()))
            self.assertTrue(next(h for h in added_sources.hand_events(flags, load_config()) if h["key"] == "remnant-karaoke")["off"])
            self.call("PUT", "/api/hand/remnant-karaoke", change)
            self.assertEqual(mine()[0]["title"], "Karaoke")
            self.assertEqual(self.call("POST", "/api/hand/remnant-karaoke/reset")[0], 200)
            self.assertEqual({e["title"] for e in mine()}, {"Sunday Karaoke"})
            self.assertEqual(self.call("PUT", "/api/hand/ica", change)[0], 404)  # not a weekly event
            # Asked about after two months, until someone says it's still on.
            def ask(days):
                rows = added_sources.hand_events(self.flags, api.load_config(), date.today() + timedelta(days=days))
                return next(h for h in rows if h["key"] == "remnant-karaoke")["ask"]
            self.flags.put("_site", "edit:remnant-karaoke", {**self.flags.for_user("_site").get("edit:remnant-karaoke", {}), "edited_at": date.today().isoformat()})
            self.assertEqual([ask(0), ask(59), ask(61)], [False, False, True])
            self.flags.put("_site", "checked:remnant-karaoke", {"at": (date.today() + timedelta(days=61)).isoformat()})
            self.assertEqual([ask(61), ask(122)], [False, True])
            self.assertEqual(self.call("POST", "/api/hand/remnant-karaoke/still-on", {})[0], 200)
            self.assertEqual(self.flags.for_user("_site")["checked:remnant-karaoke"]["at"][:4], str(date.today().year))
            for item in ("edit", "checked"):
                self.flags.put("_site", f"{item}:remnant-karaoke", None)

    def test_edit_weekly_added_on_the_site(self):
        with patch.object(api, "get_places", type("P", (), {"load": lambda s: {}, "save": lambda s, p: None})), \
                patch.object(added_sources, "check_address", lambda url: None):
            new = {"type": "weekly", "name": "Jazz", "days": {"monday": "20:00"}, "week_of_month": "2",
                   "venue": "The Pub, 2 Elm St, Cambridge, MA", "url": "https://pub.example/", "category": "music"}
            self.assertGreaterEqual(self.call("POST", "/api/sources", new)[1]["collected"], 1)
            self.assertEqual(self.call("PUT", "/api/hand/web-jazz", {**new, "week_of_month": "", "name": "Jazz Night"})[0], 200)
            row = next(r for r in self.call("GET", "/api/admin")[1]["sources"] if r["name"] == "web-jazz")
            self.assertEqual((row["label"], row["status"], row["count"] >= 4), ("Jazz Night", "ok", True))
            self.assertEqual({e["title"] for e in self.call("GET", "/api/events")[1]["events"]}, {"Jazz Night"})
            self.assertEqual(self.call("DELETE", "/api/hand/web-jazz")[0], 200)
        self.assertEqual(self.call("GET", "/api/events")[1]["events"], [])
        self.assertNotIn("web-jazz", [h["key"] for h in added_sources.hand_events(self.flags, load_config())])

    def test_weekly_and_reminders(self):
        with patch.object(added_sources, "check_address", lambda url: None), \
                patch.object(api, "get_places", lambda: type("P", (), {"load": lambda s: {}, "save": lambda s, p: None})()):
            status, data = self.call("POST", "/api/sources", {
                "type": "weekly", "name": "Trivia at The Pub", "weekday": "Tuesday", "time": "19:30",
                "venue": "The Pub, 2 Elm St, Cambridge, MA", "url": "https://pub.example/", "category": "trivia"})
        self.assertEqual((status, data["collected"] >= 3), (200, True))
        bad = {"type": "weekly", "name": "X", "weekday": "someday", "venue": "V", "url": "https://x.example/", "category": "trivia"}
        with patch.object(added_sources, "check_address", lambda url: None):
            self.assertEqual(self.call("POST", "/api/sources", bad)[0], 400)
        status, data = self.call("POST", "/api/reminders", {"name": "Remnant", "note": "Elfsight calendar"})
        self.assertEqual(status, 200)
        self.assertEqual([r["name"] for r in self.call("GET", "/api/sources")[1]["reminders"]], ["Remnant"])
        self.assertEqual(self.call("POST", "/api/reminders", {})[0], 400)
        self.assertEqual(self.call("DELETE", f"/api/sources/{data['id']}")[0], 200)
        self.assertEqual(self.call("DELETE", "/api/sources/reminder:nope")[0], 404)
