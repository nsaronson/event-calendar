import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from social_calendar import api
from social_calendar.storage.events import LocalStore, save
from social_calendar.storage.flags import LocalFlags
from social_calendar.model import TZ, Event, SourceResult

CONFIG = {"categories": {"comedy": {"name": "Comedy"}}}


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.events = LocalStore(Path(self.dir.name) / "e.json")
        self.flags = LocalFlags(Path(self.dir.name) / "f.json")
        soon = datetime.now(TZ) + timedelta(days=2)
        self.show = Event("club", "1", "Show", soon, "Club", "https://e.com", category="comedy")
        save(self.events, CONFIG, [SourceResult("club", [self.show])], datetime.now(timezone.utc))
        env = {"DEV_USER": "me@example.com", "GOOGLE_CLIENT_ID": "app"}
        self.env = patch.dict(os.environ, env)
        self.env.start()
        os.environ.pop("AWS_LAMBDA_FUNCTION_NAME", None)

    def tearDown(self):
        self.env.stop()
        self.dir.cleanup()

    def call(self, method, path, body=None, headers=None):
        result = api.route(method, path, headers or {}, json.dumps(body) if body else "",
                           events=self.events, flags=self.flags)
        return result["statusCode"], json.loads(result["body"])

    def test_events_and_flags(self):
        status, data = self.call("GET", "/api/events")
        self.assertEqual((status, [e["title"] for e in data["events"]]), (200, ["Show"]))
        self.assertNotIn("hash", data["events"][0])
        status, data = self.call("PUT", f"/api/flags/{self.show.key}", {"star": True, "going": True})
        self.assertEqual(data["flag"]["event"]["title"], "Show")
        self.assertEqual(self.call("GET", "/api/events")[1]["flags"][self.show.key]["star"], True)
        self.assertEqual([e["title"] for e in self.call("GET", "/api/history")[1]["events"]], ["Show"])
        self.call("PUT", f"/api/flags/{self.show.key}", {"star": False, "going": False})
        self.assertEqual(self.flags.for_user("me@example.com"), {})

    def test_bad_requests(self):
        self.assertEqual(self.call("PUT", "/api/flags/" + "0" * 40, {"star": True})[0], 404)
        self.assertEqual(self.call("PUT", f"/api/flags/{self.show.key}", ["x"])[0], 400)
        self.assertEqual(self.call("GET", "/api/nope")[0], 404)

    def test_sign_in_required_on_aws(self):
        with patch.dict(os.environ, {"AWS_LAMBDA_FUNCTION_NAME": "f", "ALLOWED_EMAILS": "me@example.com"}):
            self.assertEqual(self.call("GET", "/api/events")[0], 401)
            self.assertFalse(self.call("GET", "/api/config")[1]["dev"])
            bad = {"Authorization": "Bearer not.a.token"}
            self.assertEqual(self.call("GET", "/api/events", headers=bad)[0], 401)

    def test_anyone_can_see_events_but_nothing_personal(self):
        event_id = next(iter(self.events.load()))
        self.call("PUT", f"/api/flags/{event_id}", {"star": True})
        self.call("PUT", "/api/profile", {"add": {"fav_venues": "My Secret Favorite", "hidden_venues": "My Secret Hide"}})
        env = {"AWS_LAMBDA_FUNCTION_NAME": "x", "GOOGLE_CLIENT_ID": "c", "ALLOWED_EMAILS": "me@example.com"}

        allowed, asked = {"_list", "_unlisted", "_events"}, []  # where public_events.py keeps its lists

        class NoFlags:  # the public list must not even look at my data
            def shelf(shelf):
                return shelf

            def one(shelf, user, event_id):
                return shelf.for_user(user).get(event_id)

            def for_user(shelf, user):
                asked.append(user)
                return self.flags.shelf().for_user(user)

            def put(shelf, user, event_id, flag):
                asked.append(user)
                self.flags.shelf().put(user, event_id, flag)

            def __getattr__(shelf, name):
                asked.append(name)
                raise AssertionError("read the flags table")

        with patch.dict("os.environ", env):
            os.environ.pop("DEV_USER", None)
            response = api.route("GET", "/api/public/events", {}, "", events=self.events, flags=NoFlags())
            data = json.loads(response["body"])
            self.assertEqual(response["statusCode"], 200)
            self.assertEqual(sorted(data), ["categories", "events", "source_started", "version"])
            self.assertLessEqual(set(asked), allowed)
            again = api.route("GET", f"/api/public/events/{data['version']}", {}, "", events=self.events, flags=NoFlags())
            self.assertEqual(again["body"], response["body"])
            self.flags.shelf().put("_list", "00", None)  # and made from scratch
            api.route("GET", "/api/public/events", {}, "", events=self.events, flags=NoFlags())
            self.assertEqual(set(asked), allowed)
            stored = json.dumps(self.flags.shelf().for_user("_list")) + json.dumps(self.flags.shelf().for_user("_unlisted"))
            self.assertNotIn("me@example.com", stored)
            self.assertEqual([e["title"] for e in data["events"]], ["Show"])
            self.assertNotIn("favorite", data["events"][0])
            self.assertNotIn("Secret", response["body"])
            self.assertIn("s-maxage=600", response["headers"]["Cache-Control"])
            self.assertIn("stale-while-revalidate=3000", response["headers"]["Cache-Control"])
            # Everything else still needs a sign-in.
            for method, path in (("GET", "/api/events"), ("GET", "/api/mine"), ("GET", "/api/history"), ("GET", "/api/admin"), ("POST", "/api/admin/clear-new"), ("POST", "/api/posts"), ("POST", "/api/tag"), ("POST", "/api/once"), ("DELETE", "/api/once/20261220-0a0a0a0a"), ("GET", "/api/sources"),
                                 ("PUT", f"/api/flags/{event_id}"), ("PUT", "/api/profile"), ("POST", "/api/sources"),
                                 ("POST", "/api/public/events"), ("DELETE", "/api/sources/x")):
                self.assertEqual(api.route(method, path, {}, "{}", events=self.events, flags=self.flags)["statusCode"], 401, path)

    def test_an_event_link_previews_as_the_event(self):
        page = lambda event_id, method="GET": api.route(method, f"/api/public/event/{event_id}", {}, "", events=self.events, flags=self.flags)
        now = datetime.now(TZ)
        eve = (now + timedelta(days=3)).replace(hour=20, minute=30, second=0, microsecond=0)
        nasty = Event("club", "2", '"><script>alert(1)</script> & Co', eve, 'Bob\'s "Bar", 1 Main St', "https://e.com", category="comedy", city="Cambridge")
        run = Event("club", "3", "A Run", now.date(), "Club", "https://e.com", end=now.date() + timedelta(days=4), category="comedy")
        over = Event("club", "4", "Old Show", now - timedelta(days=3), "Club", "https://e.com", category="comedy")
        save(self.events, CONFIG, [SourceResult("club", [self.show, nasty, run, over])], datetime.now(timezone.utc))
        found = page(nasty.key)
        self.assertEqual((found["statusCode"], found["headers"]["Content-Type"]), (200, "text/html; charset=utf-8"))
        self.assertIn("s-maxage=600", found["headers"]["Cache-Control"])
        self.assertNotIn("<script>alert", found["body"])
        self.assertIn('og:title" content="&quot;&gt;&lt;script&gt;alert(1)&lt;/script&gt; &amp; Co"', found["body"])
        self.assertIn(f"{eve:%a, %b} {eve.day}", found["body"])
        self.assertIn(" at 8:30 PM · Bob&#x27;s &quot;Bar&quot;, Cambridge", found["body"])
        self.assertIn(f'<a class="action primary" href="/#event/{nasty.key}">', found["body"])  # works without the script
        self.assertIn(f'location.replace("/#event/{nasty.key}")', found["body"])
        self.assertIn(" – ", page(run.key)["body"])
        past = page(over.key)
        self.assertEqual(past["statusCode"], 200)
        self.assertIn("been and gone", past["body"])
        self.assertNotIn("location.replace", past["body"])
        save(self.events, CONFIG, [SourceResult("club", [self.show])], datetime.now(timezone.utc))
        self.assertIn("No longer listed", page(nasty.key)["body"])
        self.assertEqual(page(self.show.key, "HEAD")["statusCode"], 200)
        for wrong in ("0" * 40, "0" * 39, "../events", self.show.key.upper() + "x", '"><script>'):
            missing = page(wrong)
            self.assertEqual((missing["statusCode"], "location.replace" in missing["body"], wrong in missing["body"]), (404, False, False), wrong)

    def test_anyone_can_leave_a_suggestion_but_only_the_owner_reads_them(self):
        from social_calendar.website import inbox
        with patch.dict(os.environ, {"AWS_LAMBDA_FUNCTION_NAME": "x", "ALLOWED_EMAILS": "me@example.com"}):
            os.environ.pop("DEV_USER", None)
            leave = lambda **said: self.call("POST", "/api/suggest", said)[0]
            self.assertEqual(leave(kind="venue", name="  The   Den ", link="theden.example/shows", note="Good jazz", contact="a@b.example"), 200)
            self.assertEqual(leave(kind="<b>", note="Hi\x00 there", link="javascript:alert(1)"), 200)
            self.assertEqual([leave(kind="venue", name=" "), leave(note="x" * 2001), leave(name=["x"])], [400, 400, 400])
            self.assertEqual(leave(name="Buy now", company="Spam Inc"), 200)  # looks fine to the robot, isn't kept
            for method, path in (("GET", "/api/sources"), ("DELETE", "/api/suggest/20261221000000-0a0a0a0a")):
                self.assertEqual(self.call(method, path)[0], 401)
        note, den = inbox.listing(self.flags) if inbox.listing(self.flags)[0]["kind"] == "hello" else inbox.listing(self.flags)[::-1]
        self.assertEqual([den[k] for k in ("kind", "name", "link", "note", "contact")], ["venue", "The Den", "https://theden.example/shows", "Good jazz", "a@b.example"])
        self.assertEqual((note["kind"], note["note"], "link" in note), ("hello", "Hi there\njavascript:alert(1)", False))
        self.assertEqual(self.call("GET", "/api/events")[1]["ask"] - 2, sum(h["ask"] for h in self.call("GET", "/api/sources")[1]["hand"]))
        self.assertEqual(self.call("DELETE", f"/api/suggest/{den['id']}")[0], 200)
        self.assertEqual([m["id"] for m in self.call("GET", "/api/sources")[1]["inbox"]], [note["id"]])
        with patch.object(inbox, "A_DAY", 1):
            self.assertEqual(self.call("POST", "/api/suggest", {"note": "One too many"})[0], 429)

    def test_admin_is_the_owners_alone(self):
        from social_calendar.collecting import health
        health.record_run(self.flags, datetime.now(timezone.utc), {"problems": [], "updated": "1 source"})
        everything = (("DELETE", "/api/suggest/20261221000000-0a0a0a0a"), ("GET", "/api/admin"), ("POST", "/api/admin/clear-new"), ("POST", "/api/posts"), ("POST", "/api/tag"), ("POST", "/api/once"), ("DELETE", "/api/once/20261220-0a0a0a0a"), ("GET", "/api/sources"), ("POST", "/api/sources"), ("POST", "/api/sources/check"),
                      ("POST", "/api/reminders"), ("DELETE", "/api/sources/reminder:x"),
                      ("PUT", "/api/hand/druid"), ("DELETE", "/api/hand/druid"), ("POST", "/api/hand/druid/reset"), ("POST", "/api/hand/druid/still-on"))
        with patch.dict("os.environ", {"ADMIN_EMAILS": "owner@example.com"}):
            self.assertFalse(self.call("GET", "/api/events")[1]["admin"])
            self.assertNotIn("hand", self.call("GET", "/api/events")[1])
            for method, path in everything:
                self.assertEqual(self.call(method, path, {"note": "x"})[0], 403, path)
        with patch.dict("os.environ", {"ADMIN_EMAILS": "Me@Example.com"}):
            self.assertTrue(self.call("GET", "/api/events")[1]["admin"])
            status, data = self.call("GET", "/api/admin")
            self.assertEqual((status, data["run"]["updated"]), (200, "1 source"))
        # On AWS, nobody is the owner unless it says who.
        with patch.dict("os.environ", {"AWS_LAMBDA_FUNCTION_NAME": "x"}):
            self.assertFalse(api.is_admin("me@example.com"))

    def test_clear_new_shows_until_the_next_update(self):
        from social_calendar.collecting import health
        now, new = datetime.now(timezone.utc), {"new": ["Show, Club, Fri, Jan 1"], "new_more": 3, "updated": "1 source"}

        def shown():
            return self.call("GET", "/api/admin")[1]["run"]
        health.record_run(self.flags, now, new)
        self.call("POST", "/api/admin/clear-new", {"at": "an older update"})
        self.assertEqual(len(shown()["new"]), 1)
        self.assertEqual(self.call("POST", "/api/admin/clear-new", {"at": shown()["at"]})[0], 200)
        self.assertEqual((shown()["new"], shown()["new_more"], shown()["updated"]), ([], 0, "1 source"))
        health.record_run(self.flags, now, new)
        self.assertEqual(len(shown()["new"]), 1)

    def test_lambda_event_shape(self):
        event = {"requestContext": {"http": {"method": "GET"}}, "rawPath": "/api/config", "headers": {}}
        self.assertEqual(api.handler(event, None)["statusCode"], 200)

    def test_home_address(self):
        found = {"lat": 42.38, "lon": -71.1, "matched": "1 ELM ST, SOMERVILLE, MA, 02143"}
        with patch.object(api, "census_match", lambda address: found):
            status, data = self.call("PUT", "/api/profile", {"address": "1 Elm St, Somerville MA"})
        self.assertEqual((status, data["home"]["geo"]), (200, "42.38,-71.1"))
        status, data = self.call("GET", "/api/events")
        self.assertEqual(data["home"]["matched"], "1 ELM ST, SOMERVILLE, MA, 02143")
        self.assertNotIn("profile", data["flags"])  # not mixed in with event flags
        with patch.object(api, "census_match", lambda address: None):
            self.assertEqual(self.call("PUT", "/api/profile", {"address": "nowhere"})[0], 400)
        self.call("PUT", "/api/profile", {"address": ""})
        self.assertIsNone(self.call("GET", "/api/events")[1]["home"])

    def test_hidden_venues_and_series_kept_with_home(self):
        found = {"lat": 42.38, "lon": -71.1, "matched": "1 ELM ST"}
        with patch.object(api, "census_match", lambda address: found):
            self.call("PUT", "/api/profile", {"address": "1 Elm St"})
        status, data = self.call("PUT", "/api/profile", {"add": {"hidden_venues": "The Wilbur"}})
        self.assertEqual((status, data["hidden_venues"]), (200, ["The Wilbur"]))
        self.call("PUT", "/api/profile", {"add": {"hidden_series": "trivia at x|x"}})
        data = self.call("GET", "/api/events")[1]
        self.assertEqual((data["home"]["matched"], data["hidden_venues"], data["hidden_series"]),
                         ("1 ELM ST", ["The Wilbur"], ["trivia at x|x"]))
        for bad in ({"add": {"hidden_venues": ["a list"]}}, {"add": {"nope": "x"}}, {"add": "x"}, {"remove": {"fav_venues": " "}}):
            self.assertEqual(self.call("PUT", "/api/profile", bad)[0], 400)

    def test_hidden_films(self):
        status, data = self.call("PUT", "/api/profile", {"add": {"hidden_films": "The Debut (2026)"}})
        self.assertEqual((status, data["hidden_films"]), (200, ["The Debut (2026)"]))
        self.assertEqual(self.call("GET", "/api/events")[1]["hidden_films"], ["The Debut (2026)"])
        self.assertEqual(self.call("PUT", "/api/profile", {"remove": {"hidden_films": "The Debut (2026)"}})[1]["hidden_films"], [])

    def test_categories_only_from_favorites(self):
        status, data = self.call("PUT", "/api/profile", {"add": {"fav_only": "trivia"}})
        self.assertEqual((status, data["fav_only"]), (200, ["trivia"]))
        self.assertEqual(self.call("GET", "/api/events")[1]["fav_only"], ["trivia"])
        self.assertEqual(self.call("PUT", "/api/profile", {"remove": {"fav_only": "trivia"}})[1]["fav_only"], [])

    def test_categories_to_see_more_or_less_of(self):
        def put(change):
            status, data = self.call("PUT", "/api/profile", change)
            self.assertEqual(status, 200)
            saved = self.call("GET", "/api/events")[1]
            self.assertEqual((saved["more_of"], saved["less_of"]), (data["more_of"], data["less_of"]))
            return data["more_of"], data["less_of"]

        self.assertEqual(put({"add": {"more_of": "comedy"}}), (["comedy"], []))
        self.assertEqual(put({"add": {"less_of": "trivia"}}), (["comedy"], ["trivia"]))
        # Never in both: the newest choice wins, and the other categories stay.
        self.assertEqual(put({"add": {"less_of": "Comedy"}}), ([], ["Comedy", "trivia"]))
        self.assertEqual(put({"add": {"more_of": "comedy"}}), (["comedy"], ["trivia"]))
        # Balanced takes it out of both, whichever it's in.
        self.assertEqual(put({"remove": {"more_of": "trivia", "less_of": "trivia"}}), (["comedy"], []))
        self.assertEqual(put({"remove": {"more_of": "comedy", "less_of": "comedy"}}), ([], []))
        self.assertEqual(self.call("PUT", "/api/profile", {"more_of": ["comedy"]})[0], 400)  # whole lists are refused
        self.assertNotIn("more_of", self.call("GET", "/api/public/events")[1])

    def test_source_start_days_include_past_events(self):
        items = self.events.load()
        past = dict(next(iter(items.values())), id="old", start="2026-01-01T20:00:00-05:00", first_seen="2026-01-01")
        items["old"] = past
        self.events.path.write_text(json.dumps(list(items.values())))
        data = self.call("GET", "/api/events")[1]
        self.assertEqual(data["source_started"], {"club": "2026-01-01"})
        self.assertEqual([e["title"] for e in data["events"]], ["Show"])  # the past one isn't listed

    def test_favorite_venues_and_series(self):
        self.call("PUT", "/api/profile", {"add": {"fav_venues": "Goofs Comedy Club"}})
        self.call("PUT", "/api/profile", {"add": {"fav_series": "trivia at the burren|the burren"}})
        data = self.call("GET", "/api/events")[1]
        self.assertEqual((data["fav_venues"], data["fav_series"]),
                         (["Goofs Comedy Club"], ["trivia at the burren|the burren"]))
        # Same name, written differently: not added twice, and it can be removed.
        data = self.call("PUT", "/api/profile", {"add": {"fav_venues": "GOOFS  Comedy Club!"}})[1]
        self.assertEqual(data["fav_venues"], ["Goofs Comedy Club"])
        self.call("PUT", "/api/profile", {"remove": {"fav_venues": "goofs comedy-club"}})
        self.assertEqual(self.call("GET", "/api/events")[1]["fav_venues"], [])
        # A page from before this change sends whole lists; they're refused, and nothing is lost.
        self.assertEqual(self.call("PUT", "/api/profile", {"fav_series": []})[0], 400)
        self.assertEqual(len(self.call("GET", "/api/events")[1]["fav_series"]), 1)
