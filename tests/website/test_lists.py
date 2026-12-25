import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from social_calendar import api
from social_calendar.website import auth, lists, change_email
from social_calendar.storage.events import LocalStore, save
from social_calendar.storage.flags import LocalFlags
from social_calendar.model import TZ, Event, SourceResult

CONFIG = {"categories": {"film": {"name": "Film"}}, "sources": {}}


class ListsTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.events = LocalStore(Path(self.dir.name) / "e.json")
        self.flags = LocalFlags(Path(self.dir.name) / "f.json")
        soon = (datetime.now(TZ) + timedelta(days=2)).replace(hour=20, minute=0, second=0, microsecond=0)
        film = lambda n, title, days: Event("brattle", n, title, soon + timedelta(days=days), "Brattle, 40 Brattle St", f"https://b.example/{n}", category="film")
        self.films = [film("1", "Stalker", 0), film("2", "Stalker", 1), film("3", "Playtime", 3)]
        save(self.events, CONFIG, [SourceResult("brattle", self.films)], datetime.now(timezone.utc))
        self.env = patch.dict(os.environ, {"GOOGLE_CLIENT_ID": "app", "ALLOWED_EMAILS": "me@x.com",
                                           "ADMIN_EMAILS": "me@x.com", "SESSION_SECRET": "s", "AWS_LAMBDA_FUNCTION_NAME": "f"})
        self.env.start()
        os.environ.pop("DEV_USER", None)
        auth._secret = None
        self.sam, self.me = self.login("sam@x.com", "Sam Q. Surname"), self.login("me@x.com", "Me")

    def tearDown(self):
        self.env.stop()
        auth._secret = None
        self.dir.cleanup()

    def raw(self, method, path, body=None, token=None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return api.route(method, path, headers, json.dumps(body) if body is not None else "", events=self.events, flags=self.flags)

    def call(self, *args, **kwargs):
        result = self.raw(*args, **kwargs)
        return result["statusCode"], json.loads(result["body"])

    def login(self, email, name):
        with patch.object(auth, "verify_claims", lambda *a, **k: {"email": email, "name": name}):
            return self.call("POST", "/api/session", token="google")[1]["session"]

    def make(self, **more):
        status, data = self.call("POST", "/api/lists", {"title": "January", "add": self.films[0].key, **more}, self.sam)
        self.assertEqual(status, 200, data)
        return data["id"]

    def change(self, list_id, change, token=None):
        return self.call("PUT", f"/api/lists/{list_id}", change, token or self.sam)

    def test_draft_then_published_then_taken_down(self):
        made = self.make()
        self.assertEqual(self.call("GET", f"/api/public/lists/{made}")[0], 404)
        self.assertEqual(self.change(made, {"public": True})[0], 200)
        answer = self.raw("GET", f"/api/public/lists/{made}")
        self.assertIn("s-maxage=60", answer["headers"]["Cache-Control"])
        self.assertNotIn("sam@x.com", answer["body"])
        self.assertNotIn("Surname", answer["body"])  # only a first name, unless they type more
        shared = json.loads(answer["body"])
        self.assertEqual((shared["title"], shared["by"], [p["title"] for p in shared["picks"]]), ("January", "Sam", ["Stalker"]))
        self.change(made, {"public": False})
        missing = self.raw("GET", f"/api/public/lists/{made}")
        self.assertEqual((missing["statusCode"], missing["headers"]["Cache-Control"]), (404, "no-store"))

    def test_a_list_link_previews_only_once_published(self):
        page = lambda list_id: self.raw("GET", f"/api/public/list/{list_id}")
        made = self.make(title="<b>Best</b> films", intro="")
        nothing = page("0" * 12)
        self.assertEqual((nothing["statusCode"], nothing["headers"]["Cache-Control"]), (404, "no-store"))
        self.assertEqual(page(made), nothing)  # a draft looks like no list at all
        self.change(made, {"public": True, "intro": 'Worth "the" trip'})
        found = page(made)
        self.assertEqual(found["statusCode"], 200)
        self.assertIn("s-maxage=60", found["headers"]["Cache-Control"])
        self.assertIn('og:title" content="&lt;b&gt;Best&lt;/b&gt; films"', found["body"])
        self.assertIn('og:description" content="1 pick by Sam: Worth &quot;the&quot; trip"', found["body"])
        self.assertIn(f'href="/#list/{made}"', found["body"])
        for private in ("sam@x.com", "Surname", "<b>"):
            self.assertNotIn(private, found["body"])
        self.change(made, {"intro": ""})
        self.assertIn("1 pick by Sam: Stalker", page(made)["body"])
        self.call("PUT", f"/api/admin/lists/{made}", {"blocked": True}, self.me)
        self.assertEqual(page(made), nothing)
        self.assertEqual(page("x" * 12)["statusCode"], 404)

    def test_the_site_owner_can_take_a_list_down(self):
        made = self.make()
        seen = lambda: self.call("GET", "/api/admin", token=self.me)[1]["published"]
        block = lambda on, token: self.call("PUT", f"/api/admin/lists/{made}", {"blocked": on}, token)[0]
        self.assertEqual((seen(), block(True, self.me)), ([], 404))  # drafts are nobody else's business
        self.change(made, {"public": True})
        self.change(made, {"title": "Renamed"})
        self.assertEqual([(p["id"], p["title"], p["owner"], p["blocked"]) for p in seen()], [(made, "Renamed", "sam@x.com", False)])
        self.assertEqual(block(True, self.sam), 403)
        self.assertEqual(block(True, self.me), 200)
        self.assertEqual(self.call("GET", f"/api/public/lists/{made}")[0], 404)
        self.assertEqual(self.change(made, {"public": True})[0], 400)
        self.assertEqual(self.change(made, {"title": "Still mine"})[0], 200)
        self.assertEqual((seen()[0]["blocked"], self.call("GET", "/api/lists", token=self.sam)[1]["lists"][0]["blocked"]), (True, True))
        self.assertEqual(block(False, self.me), 200)
        self.assertEqual((seen(), self.change(made, {"public": True})[0]), ([], 200))
        self.call("DELETE", f"/api/lists/{made}", token=self.sam)
        self.assertEqual(seen(), [])

    def test_anyone_can_sign_in_but_only_known_addresses_get_emails(self):
        profile = lambda token: {k: self.call("GET", "/api/events", token=token)[1][k] for k in ("admin", "emails", "can_email")}
        self.assertEqual(profile(self.sam), {"admin": False, "emails": False, "can_email": False})
        self.assertEqual(profile(self.me), {"admin": True, "emails": True, "can_email": True})
        self.call("PUT", "/api/profile", {"emails": True}, self.sam)
        self.call("PUT", f"/api/flags/{self.films[0].key}", {"star": True}, self.sam)
        self.call("PUT", f"/api/flags/{self.films[0].key}", {"star": True}, self.me)
        old = self.events.load()[self.films[0].key]
        gone = [{"id": old["id"], "kind": "gone", "old": old, "new": old}]
        self.assertEqual(list(change_email.messages(gone, self.flags.everyone())), ["me@x.com"])

    def test_one_bad_address_does_not_stop_the_other_emails(self):
        old = self.events.load()[self.films[0].key]
        gone, sent = [{"id": old["id"], "kind": "gone", "old": old, "new": old}], []
        for who in ("a@x.com", "b@x.com"):
            self.flags.put(who, old["id"], {"star": True})

        class Ses:
            def send_email(self, Destination, **_):
                if Destination["ToAddresses"] == ["a@x.com"]:
                    raise RuntimeError("not verified")
                sent.extend(Destination["ToAddresses"])
        with patch.dict(os.environ, {"NOTIFY_FROM": "me@x.com"}):
            self.assertEqual(change_email.send_all(gone, self.flags, Ses()), 1)
        self.assertEqual(sent, ["b@x.com"])

    def test_each_person_has_their_own(self):
        made = self.make()
        self.assertEqual(self.call("GET", "/api/lists")[0], 401)
        self.assertEqual(self.call("GET", "/api/lists", token=self.me)[1]["lists"], [])
        self.assertEqual(self.call("GET", "/api/events", token=self.me)[1]["lists"], [])
        self.assertEqual(self.change(made, {"title": "Mine now"}, self.me)[0], 404)
        self.assertEqual(self.call("DELETE", f"/api/lists/{made}", token=self.me)[0], 404)
        self.assertEqual(self.call("GET", "/api/events", token=self.sam)[1]["lists"][0]["title"], "January")
        self.assertNotIn("lists", self.call("GET", "/api/public/events")[1])
        self.assertEqual(self.call("GET", "/api/admin", token=self.sam)[0], 403)  # lists don't bring the Dashboard
        self.assertEqual(self.call("DELETE", f"/api/lists/{made}", token=self.sam)[1]["lists"], [])

    def test_one_change_at_a_time(self):
        made = self.make()
        self.change(made, {"add": self.films[1].key})  # another date of the same film
        self.change(made, {"add": self.films[2].key})
        picks = lambda: self.call("GET", "/api/lists", token=self.sam)[1]["lists"][0]["picks"]
        stalker, playtime = [p["key"] for p in picks()]
        self.assertEqual((stalker, playtime), ("Stalker|Brattle", "Playtime|Brattle"))
        both = [f.key for f in self.films[:2]]
        self.assertEqual(([p["only"] for p in picks()]), [both, [self.films[2].key]])
        self.change(made, {"pick": {"key": stalker, "only": []}})  # every date...
        self.change(made, {"add": both[0]})
        self.assertEqual(picks()[0]["only"], [])  # ...stays every date
        self.change(made, {"pick": {"key": stalker, "note": "Bring snacks.\nReally."}})
        self.change(made, {"order": [playtime]})
        self.assertEqual([(p["title"], p["note"]) for p in picks()], [("Playtime", ""), ("Stalker", "Bring snacks.\nReally.")])
        self.change(made, {"pick": {"key": stalker, "only": [self.films[0].key]}})
        pick = picks()[1]
        self.assertEqual((pick["only"], pick["first"], pick["note"]), ([self.films[0].key], pick["last"], "Bring snacks.\nReally."))
        self.change(made, {"remove": playtime})
        self.assertEqual([p["title"] for p in picks()], ["Stalker"])

    def test_adding_a_repeating_event_adds_only_that_date(self):
        made = self.make()
        pick = lambda: self.call("GET", "/api/lists", token=self.sam)[1]["lists"][0]["picks"][0]
        self.assertEqual((pick()["only"], pick()["first"]), ([self.films[0].key], pick()["last"]))
        self.change(made, {"add": self.films[0].key})  # twice is once
        self.assertEqual(pick()["only"], [self.films[0].key])
        with patch.object(lists, "DATES", 1):
            self.assertEqual(self.change(made, {"add": self.films[1].key})[0], 400)
        self.change(made, {"add": self.films[1].key})
        self.assertLess(pick()["first"], pick()["last"])

    def test_an_event_of_your_own(self):
        made = self.make()
        picks = lambda: self.call("GET", "/api/lists", token=self.sam)[1]["lists"][0]["picks"]
        typed = {"title": "Dune", "venue": "AMC Boston Common, Boston", "date": "2027-01-08", "time": "19:30", "url": "https://amc.example/dune"}
        self.assertEqual(self.change(made, {"own": typed})[0], 200)
        mine = picks()[1]
        self.assertEqual((mine["title"], mine["first"], mine["own"]), ("Dune", "2027-01-08T19:30:00-05:00", True))
        self.change(made, {"pick": {"key": mine["key"], "note": "Big screen"}})
        self.change(made, {"own": {"key": mine["key"], "title": "Dune 3", "venue": "AMC"}})  # no date is fine
        self.assertEqual([(p["title"], p["first"], p["note"]) for p in picks()[1:]], [("Dune 3", "", "Big screen")])
        self.change(made, {"public": True})
        self.assertEqual(self.call("GET", f"/api/public/lists/{made}")[1]["picks"][1]["title"], "Dune 3")
        self.assertNotIn("Dune", self.raw("GET", "/api/public/events")["body"])  # on the list only
        for wrong in ("x", {**typed, "title": ""}, {**typed, "venue": " "}, {**typed, "url": "javascript:alert(1)"}, {**typed, "date": "soon"},
                      {**typed, "date": ""}, {**typed, "time": "25:00"}, {**typed, "key": "own:nope"}, {**typed, "key": "Stalker|Brattle"}, {**typed, "title": 3}):
            self.assertEqual(self.change(made, {"own": wrong})[0], 400, wrong)
        self.change(made, {"remove": mine["key"]})
        self.assertEqual(len(picks()), 1)

    def test_picks_outlive_their_events(self):
        made = self.make()
        self.events.path.write_text("[]")
        self.assertEqual(self.change(made, {"title": "Old", "public": True})[0], 200)
        pick = self.call("GET", f"/api/public/lists/{made}")[1]["picks"][0]
        self.assertEqual((pick["title"], pick["venue"], pick["url"]), ("Stalker", "Brattle, 40 Brattle St", "https://b.example/1"))

    def test_wrong_changes(self):
        made = self.make()
        for wrong in ({"title": " "}, {"title": 3}, {"title": "x" * 101}, {"intro": "x" * 2001}, {"add": "0" * 40}, {"add": ["x"]},
                      {"pick": "x"}, {"pick": {"key": "Nope|Brattle", "note": "x"}}, {"pick": {"key": "Stalker|Brattle", "note": "x" * 1001}},
                      {"pick": {"key": "Stalker|Brattle", "only": ["x"]}}, {"pick": {"key": "Stalker|Brattle", "only": ["0" * 40]}},
                      {"order": "x"}, ["x"]):
            self.assertEqual(self.change(made, wrong)[0], 400, wrong)
        self.assertEqual(self.change("0" * 12, {"title": "x"})[0], 404)
        self.assertEqual(self.call("PUT", "/api/lists", {}, self.sam)[0], 404)
        self.change(made, {"remove": "Stalker|Brattle"})
        self.assertEqual(self.change(made, {"public": True})[0], 400)  # nothing on it
        with patch.object(lists, "EACH", 1):
            self.assertEqual(self.call("POST", "/api/lists", {"title": "Two"}, self.sam)[0], 400)


if __name__ == "__main__":
    unittest.main()
