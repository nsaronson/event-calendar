"""The list made once for everyone: always right, whatever happens to the stored copy."""
import base64
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from social_calendar import api
from social_calendar.storage import public_events
from social_calendar.storage.events import LocalStore, save
from social_calendar.storage.flags import DynamoFlags, LocalFlags
from social_calendar.model import TZ, Event, SourceResult
from tests.site import SCRIPTS, read

CODE = Path(__file__).resolve().parent.parent.parent
CONFIG = {"categories": {"comedy": {"name": "Comedy"}, "music": {"name": "Live Music"}}}


def show(number, title="", **more):
    more = {"start": datetime.now(TZ) + timedelta(days=2, hours=number), "category": "comedy", **more}
    return Event("club", str(number), title or f"Show {number}", more.pop("start"), "Club, 1 Main St", "https://e.com", **more)


class CountedStore(LocalStore):
    """Counts how often the whole table is read. `during` runs once, halfway through a read."""
    reads, during = 0, None

    def load(self):
        self.reads += 1
        found = super().load()
        if self.during:
            run, self.during = self.during, None
            run()
        return found

    def signature(self):
        return ""  # as on AWS: only the marks tell


class PrebuiltTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.events, self.flags = CountedStore(Path(folder.name) / "e.json"), LocalFlags(Path(folder.name) / "f.json")
        env = patch.dict(os.environ, {"DEV_USER": "me@example.com"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("AWS_LAMBDA_FUNCTION_NAME", None)
        self.shows = [show(n) for n in range(4)]
        self.save(self.shows)

    def save(self, shows):
        save(public_events.Marked(self.events, self.flags.shelf()), CONFIG, [SourceResult("club", shows)], datetime.now(timezone.utc))
        self.events.reads = 0

    def call(self, method, path, body=None, headers=None):
        result = api.route(method, path, headers or {}, json.dumps(body) if body is not None else "", events=self.events, flags=self.flags)
        self.last = result
        return json.loads(result["body"]) if not result.get("isBase64Encoded") else result

    def titles(self, path="/api/public/events"):
        return [e["title"] for e in self.call("GET", path)["events"]]

    def test_the_table_is_read_once(self):
        before = self.titles()  # the first visit after a deploy, with nothing stored
        self.assertEqual((before, self.events.reads), (["Show 0", "Show 1", "Show 2", "Show 3"], 1))
        self.assertEqual(self.titles(), before)
        version = self.call("GET", "/api/mine")["version"]
        self.assertEqual(self.titles(f"/api/public/events/{version}"), before)
        self.call("PUT", f"/api/flags/{self.shows[0].key}", {"star": True})
        self.assertEqual(api.route("GET", f"/api/public/event/{self.shows[0].key}", {}, "", events=self.events, flags=self.flags)["statusCode"], 200)
        self.assertEqual(self.events.reads, 1)

    def test_compressed_for_whoever_takes_it(self):
        plain = self.call("GET", "/api/public/events")
        packed = self.call("GET", "/api/public/events", headers={"Accept-Encoding": "gzip, br"})
        self.assertEqual((packed["headers"]["Content-Encoding"], packed["headers"]["Vary"]), ("gzip", "Accept-Encoding"))
        self.assertEqual(json.loads(gzip.decompress(base64.b64decode(packed["body"]))), plain)

    def test_only_the_right_version_is_kept_for_long(self):
        version = self.call("GET", "/api/mine")["version"]
        self.call("GET", f"/api/public/events/{version}")
        self.assertIn("immutable", self.last["headers"]["Cache-Control"])
        self.assertEqual(self.call("GET", "/api/public/events/" + "0" * 16)["version"], version)  # today's, instead
        self.assertEqual(self.last["headers"]["Cache-Control"], "no-store")

    def test_a_page_gets_the_version_it_was_told_of_during_a_sync(self):
        version = self.call("GET", "/api/mine")["version"]
        self.save([*self.shows, show(9)])
        self.assertEqual(self.call("GET", f"/api/public/events/{version}")["version"], version)
        self.assertEqual(self.events.reads, 0)
        self.assertIn("Show 9", self.titles())

    def test_every_change_to_events_shows_at_once(self):
        day = (datetime.now(TZ) + timedelta(days=5)).date()
        weekly = {"type": "weekly", "name": "Quiz Night", "venue": "The Pub", "city": "Boston", "url": "https://example.com/quiz",
                  "weekday": f"{day:%A}".lower(), "time": "19:30", "category": "trivia", "geo": "42.36,-71.06"}
        once = {"title": "One Night Only", "date": day.isoformat(), "time": "20:00", "venue": "The Pub", "category": "comedy"}
        seen = [self.call("GET", "/api/mine")["version"]]

        def changed(what):
            self.assertEqual(self.last["statusCode"], 200, (what, self.last["body"]))
            mine = self.call("GET", "/api/mine")["version"]
            self.assertNotIn(mine, seen, what)
            seen.append(mine)
            fresh = self.call("GET", f"/api/public/events/{mine}")
            old = self.call("GET", "/api/events")
            self.assertEqual([e["id"] for e in fresh["events"]], [e["id"] for e in old["events"]], what)
            return {e["title"]: e for e in fresh["events"]}

        with patch.object(api, "locate"), patch.object(api, "get_places"), patch.object(api.added_sources, "check_address"):  # these go online
            made = self.call("POST", "/api/once", once)
            self.assertIn("One Night Only", changed("add a one-time event"))
            self.call("PUT", f"/api/once/{made['id']}", {**once, "title": "One More Night"})
            self.assertIn("One More Night", changed("edit a one-time event"))
            self.call("DELETE", f"/api/once/{made['id']}")
            self.assertNotIn("One More Night", changed("delete a one-time event"))
            self.call("POST", "/api/tag", {"id": self.shows[0].key, "category": "music"})
            self.assertEqual(changed("correct a category")["Show 0"]["category"], "music")
            added = self.call("POST", "/api/sources", weekly)
            self.assertIn("Quiz Night", changed("add a source"))
            key = added["id"].split(":")[1]
            self.call("PUT", f"/api/hand/{key}", {**weekly, "name": "Pub Quiz"})
            self.assertIn("Pub Quiz", changed("edit a weekly event"))
            self.call("POST", f"/api/hand/{key}/reset", {})
            self.assertIn("Quiz Night", changed("put a weekly event back"))
            self.call("DELETE", f"/api/sources/{added['id']}")
            self.assertNotIn("Quiz Night", changed("remove a source"))

    def test_nothing_writes_events_without_a_mark(self):
        for path in (CODE / "social_calendar").rglob("*.py"):
            for line in path.read_text().splitlines():
                if "get_store()" in line and not line.startswith("def "):
                    self.assertIn("Marked(", line, path.name)

    def test_a_change_during_a_build_counts(self):
        # The list being made has the events from before the change, and mustn't pass for the new one.
        marked = public_events.Marked(self.events, self.flags.shelf())
        self.events.during = lambda: marked.write([{**next(iter(LocalStore(self.events.path).load().values())), "title": "Renamed"}])
        self.assertNotIn("Renamed", self.titles())
        self.assertIn("Renamed", self.titles())

    def test_a_list_made_during_a_write_doesnt_count(self):
        write = LocalStore.write

        def slow(store, items):
            self.assertNotIn("Show 9", self.titles())  # someone visits before it's saved
            write(store, items)
        with patch.object(CountedStore, "write", slow):
            self.save([*self.shows, show(9)])
        self.assertIn("Show 9", self.titles())

    def test_a_write_that_fails_still_marks(self):
        self.titles()
        with patch.object(CountedStore, "write", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.save([show(9)])
        self.events.reads = 0
        self.titles()
        self.assertEqual(self.events.reads, 1)

    def test_a_damaged_list_is_made_again(self):
        def damage(change):
            shelf = self.flags.shelf()
            for name in ("_list", "_unlisted"):
                for key, item in shelf.for_user(name).items():
                    shelf.put(name, key, change(key, dict(item)))
        with patch.object(public_events, "PIECE", 100):
            right = self.call("GET", "/api/public/events")
            for what, change in {
                "a piece missing": lambda key, item: None if key == "01" else item,
                "no first piece": lambda key, item: None if key == "00" else item,
                "pieces of two lists": lambda key, item: {**item, "version": "f" * 16} if key == "01" else item,
                "a piece from another list": lambda key, item: {**item, "data": item["data"][::-1]} if key == "01" else item,
                "cut short": lambda key, item: {**item, "data": item["data"][:5]},
                "nonsense": lambda key, item: {"data": 7, "pieces": "x"},
                "too old": lambda key, item: {**item, "made": "2026-01-01T00:00:00+00:00"},
            }.items():
                damage(change)
                self.events.reads = 0
                self.assertEqual(self.call("GET", "/api/public/events"), right, what)
                self.assertEqual(self.events.reads, 1, what)
                self.assertEqual(self.call("GET", "/api/mine")["version"], right["version"], what)

    def test_a_shorter_list_ignores_what_a_longer_one_left(self):
        with patch.object(public_events, "PIECE", 100):
            self.titles()
            long = len(self.flags.shelf().for_user("_list"))
            self.save(self.shows[:1])
            self.assertEqual((self.titles(), self.titles(), self.events.reads), (["Show 0"], ["Show 0"], 1))
            self.assertEqual(len(self.flags.shelf().for_user("_list")), long)

    def test_no_shelf_at_all_is_as_before(self):
        class Broken:
            def __getattr__(self, name):
                raise RuntimeError("DynamoDB is having a day")
        with patch.object(LocalFlags, "shelf", lambda flags: Broken()):
            self.assertEqual(len(self.titles()), 4)
            self.assertEqual(self.call("GET", "/api/events")["user"], "me@example.com")
            self.assertEqual(self.call("PUT", f"/api/flags/{self.shows[0].key}", {"star": True})["flag"]["star"], True)

    def test_new_categories_and_new_code_make_a_new_list(self):
        shelf, categories = self.flags.shelf(), {"comedy": {"name": "Comedy"}, "music": {"name": "Music"}}
        first = public_events.version(self.events, shelf, categories)
        self.assertEqual(public_events.version(self.events, shelf, dict(categories)), first)
        self.assertNotEqual(public_events.version(self.events, shelf, {"comedy": {"name": "Stand-up"}, "music": {"name": "Music"}}), first)
        self.assertNotEqual(public_events.version(self.events, shelf, dict(reversed(categories.items()))), first)
        with patch.object(public_events, "code", lambda: "newer"):
            self.assertNotEqual(public_events.version(self.events, shelf, categories), first)

    def test_only_my_delisted_events_reach_me(self):
        self.call("PUT", f"/api/flags/{self.shows[0].key}", {"star": True})
        self.save(self.shows[2:])  # the venue drops 0 and 1
        self.assertEqual([e["title"] for e in self.call("GET", "/api/mine")["unlisted"]], ["Show 0"])
        self.assertEqual(self.titles(), ["Show 2", "Show 3"])

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_the_page_puts_together_what_api_events_gives(self):
        now, today = datetime.now(TZ), datetime.now(TZ).date()
        shows = [*self.shows, show(10, "On today", start=today), show(11, "Runs on", start=today - timedelta(days=9), end=today),
                 show(12, "Over by now", start=now + timedelta(seconds=1)), show(13, start=self.shows[0].start), show(14, start=self.shows[0].start)]
        self.save(shows)
        for number in (0, 1, 5):
            self.call("PUT", f"/api/flags/{shows[number].key}", {"star": True})
        dropped = [s for s in shows if s not in (shows[0], shows[5])]
        self.save(dropped)
        public, mine = self.call("GET", "/api/public/events"), self.call("GET", "/api/mine")
        self.assertIn("Over by now", [e["title"] for e in public["events"]])
        code = read(SCRIPTS)
        functions = [re.search(rf"^(?:(?:async )?function {name}\(.*?\n\}}|const {name}\b.*?;(?= *//|\n(?![ }}])))", code, re.S | re.M).group(0)
                     for name in ("TZ", "dayFormat", "parts", "localDay", "today", "startDays", "firstDay", "lastDay", "signedIn", "SHARED", "stillOn", "byStart", "everything")]
        script = "\n".join(functions) + """
            const state = { token: "s1.me" }, asked = [];
            const { public: list, mine, both, old } = JSON.parse(require("fs").readFileSync(0));
            let answers = {};
            const api = async (path) => { asked.push(path); if (!answers[path]) throw new Error(path); return JSON.parse(JSON.stringify(answers[path])); };
            (async () => {
              await new Promise((done) => setTimeout(done, 1100));
              const out = {}, run = async (name, given, own = true) => { asked.length = 0; answers = given; out[name] = [await everything(own), [...asked]]; };
              const version = `/api/public/events/${mine.version}`;
              await run("usual", { "/api/public/events": list, "/api/mine": mine });
              await run("older", { "/api/public/events": old, "/api/mine": mine, [version]: list });
              await run("fallback", { "/api/public/events": list, "/api/events": both });
              await run("guest", { "/api/public/events": list }, false);
              state.token = null;
              out.signedOut = await everything(true).then(() => "", (error) => error.message);
              console.log(JSON.stringify(out));
            })();"""
        both = self.call("GET", "/api/events")
        given = {"public": public, "mine": mine, "both": both, "old": {**public, "version": "old", "events": []}}
        result = subprocess.run(["node", "-e", script], input=json.dumps(given), capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        want = self.call("GET", "/api/events")  # asked again now that one is over
        self.assertNotIn("Over by now", [e["title"] for e in want["events"]])
        self.assertIn("gone", [e["status"] for e in want["events"]])
        for e in want["events"]:
            e.pop("favorite")  # from config.toml; the page doesn't use it
        for name in ("usual", "older"):
            found = out[name][0]
            self.assertEqual((found.pop("version"), len(found.pop("unlisted"))), (public["version"], 2))
            for e in found["events"]:
                e.pop("favorite", None)
            self.assertEqual([e["start"] for e in found["events"]], [e["start"] for e in want["events"]], name)
            by_id = lambda data: {**data, "events": sorted(data["events"], key=lambda e: e["id"])}  # any order at the same time
            self.assertEqual(by_id(found), by_id(want), name)
        self.assertEqual(out["older"][1], ["/api/public/events", "/api/mine", f"/api/public/events/{mine['version']}"])
        self.assertEqual(out["fallback"][0], both)
        self.assertEqual([e["id"] for e in out["guest"][0]["events"]], [e["id"] for e in want["events"] if e["status"] == "active"])
        self.assertEqual(out["guest"][1], ["/api/public/events"])
        self.assertTrue(out["signedOut"])

    def test_the_page_never_needs_the_configured_favorites(self):
        for path in (CODE / "site").glob("js/*.js"):
            self.assertIsNone(re.search(r"\be\.favorite\b|\bfavorite:", path.read_text()), path.name)


class SyncTest(unittest.TestCase):
    def test_the_sync_leaves_a_list_ready(self):
        from social_calendar import main
        with tempfile.TemporaryDirectory() as folder:
            store, flags = CountedStore(Path(folder) / "e.json"), LocalFlags(Path(folder) / "f.json")
            config = {**api.load_config(), "sources": {"club": {"type": "fake", "category": "comedy"}}}
            names = {"get_store": lambda: store, "get_flags": lambda: flags, "get_places": lambda: None, "full_config": lambda: config,
                     "load_keys": lambda: None, "locate": lambda *_: {"found": 0, "missing": 0},
                     "collect_each": lambda *_: [SourceResult("club", [show(1)])]}
            with patch.multiple(main, **names), patch("builtins.print"):
                main.run()
                store.reads = 0
                found = json.loads(api.route("GET", "/api/public/events", {}, "", events=store, flags=flags)["body"])
                self.assertEqual(([e["title"] for e in found["events"]], store.reads), (["Show 1"], 0))
                with patch.object(public_events, "build", side_effect=RuntimeError("no room")):
                    main.run()  # a list that can't be made doesn't stop the sync


class DynamoShelfTest(unittest.TestCase):
    """What the functions are allowed to do, and what fits: template.yaml gives the sync
    no way to delete from the flags table, and an item can't pass 400 KB."""

    def test_fits_the_flags_table(self):
        class Table:
            def __init__(table):
                table.items = {}

            def query(table, KeyConditionExpression, ConsistentRead=False, ExclusiveStartKey=None):
                self.assertTrue(ConsistentRead)
                user, key = KeyConditionExpression
                found = [i for (u, k), i in sorted(table.items.items()) if u == user and key in (None, k)
                         and (ExclusiveStartKey is None or k > ExclusiveStartKey["event_id"])]
                page = found[:2]  # as DynamoDB pages at 1 MB
                return {"Items": page, **({"LastEvaluatedKey": {"event_id": page[-1]["event_id"]}} if len(found) > 2 else {})}

            def put_item(table, Item):
                self.assertLess(len(json.dumps(Item)), 400_000)
                table.items[Item["user"], Item["event_id"]] = Item

            def scan(table):
                return {"Items": list(table.items.values())}

        class Both(tuple):
            def __and__(self, other):
                return Both((self[0] or other[0], self[1] or other[1]))

        class Key:
            def __init__(self, name):
                self.name = name

            def eq(self, value):
                return Both((value, None) if self.name == "user" else (None, value))

        fake = types.ModuleType("boto3.dynamodb.conditions")
        fake.Key = Key
        with patch.dict(sys.modules, {"boto3": types.ModuleType("boto3"), "boto3.dynamodb": types.ModuleType("boto3.dynamodb"),
                                      "boto3.dynamodb.conditions": fake}):
            flags = DynamoFlags("x", table=Table())
            flags.put("me@example.com", "a" * 40, {"star": True})
            flags.put("_events", "mark", {"at": "1"})
            text = base64.b64encode(os.urandom(700_000)).decode()
            public_events.keep(flags.shelf(), "_list", "v1", text)
            self.assertEqual(public_events.kept(flags.shelf(), "_list"), ("v1", text))
            self.assertEqual(flags.for_user("me@example.com"), {"a" * 40: {"star": True}})
            self.assertNotIn("_list", flags.everyone())
            self.assertEqual(flags.everyone()["me@example.com"], {"a" * 40: {"star": True}})
