import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from social_calendar.events import DynamoStore, LocalStore, save
from social_calendar.model import TZ, Event, SourceResult

NOW = datetime(2027, 1, 10, 12, tzinfo=timezone.utc)
CONFIG = {"categories": {"comedy": {"name": "Comedy"}, "music": {"name": "Live Music"}}}


def show(uid="1", category="comedy", start=None, title="Show"):
    start = start or (NOW + timedelta(days=5)).astimezone(TZ)
    return Event("club", uid, title, start, "Club", "https://example.com", category=category)


class SaveTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.store = LocalStore(Path(self.dir.name) / "events.json")

    def tearDown(self):
        self.dir.cleanup()

    def go(self, *events, now=NOW, **result):
        return save(self.store, CONFIG, [SourceResult("club", list(events), **result)], now)

    def item(self, uid="1"):
        return self.store.load()[show(uid).key]

    def test_adds_once(self):
        self.assertEqual(self.go(show())["added"], 1)
        self.assertEqual(self.go(show())["unchanged"], 1)
        self.assertEqual(self.item()["first_seen"], "2027-01-10")

    def test_partial_source_waits_before_gone(self):
        config = {**CONFIG, "sources": {"club": {"partial": True}}}
        start = (NOW + timedelta(days=60)).astimezone(TZ)
        def go(days, *events):
            changes = []
            save(self.store, config, [SourceResult("club", list(events))], NOW + timedelta(days=days), changes=changes)
            return self.item()["status"], self.item().get("missing_since"), [c["kind"] for c in changes]
        go(0, show(start=start))
        self.assertEqual(go(1), ("active", "2027-01-11", []))
        self.assertEqual(go(10), ("active", "2027-01-11", []))
        self.assertEqual(go(11, show(start=start)), ("active", None, []))  # listed again: the wait starts over
        self.assertEqual(go(12), ("active", "2027-01-22", []))
        self.assertEqual(go(25), ("active", "2027-01-22", []))
        self.assertEqual(go(26), ("gone", "2027-01-22", ["gone"]))
        self.assertEqual(go(27, show(start=start)), ("active", None, ["back"]))

    def test_update_keeps_first_seen(self):
        self.go(show())
        self.assertEqual(self.go(show(title="New"), now=NOW + timedelta(days=1))["updated"], 1)
        self.assertEqual((self.item()["title"], self.item()["first_seen"]), ("New", "2027-01-10"))

    def test_dropped_event_is_marked_gone_then_can_return(self):
        self.go(show("1"), show("2"))
        self.assertEqual(self.go(show("1"))["gone"], 1)
        self.assertEqual(self.item("2")["status"], "gone")
        self.assertEqual(self.go(show("1"), show("2"))["back"], 1)
        self.assertEqual(self.item("2")["status"], "active")

    def test_new_id_for_the_same_show_keeps_the_old_one(self):
        def go(*events, days=0):
            changes = []
            return save(self.store, CONFIG, [SourceResult("club", list(events))], NOW + timedelta(days=days), changes=changes), changes
        go(show("old", title="\u201cLive\u201d Band"), show("other", title="Other"))
        counts, changes = go(show("new", title='"Live" Band'), show("other", title="Other"), days=1)  # read from another site
        self.assertEqual((counts["added"], counts["gone"], changes), (0, 0, []))
        self.assertNotIn(show("new").key, self.store.load())
        self.assertEqual((self.item("old")["first_seen"], self.item("old")["title"]), ("2027-01-10", '"Live" Band'))
        counts, _ = go(show("new", title='"Live" Band'), show("other", title="Other"), days=1)
        self.assertEqual(counts["unchanged"], 2)
        counts, changes = go(show("new", title="Band, late show"), show("other", title="Other"), days=1)  # later changes still follow it
        self.assertEqual([(c["kind"], c["id"]) for c in changes], [("changed", show("old").key)])
        self.assertEqual(go(show("other", title="Other"), days=1)[0]["gone"], 1)
        self.assertEqual(go(show("new", title="Band, late show"), show("other", title="Other"), days=1)[0]["back"], 1)

    def test_a_different_show_gets_its_own_id(self):
        self.go(show("a"))
        counts = self.go(show("b", title="Something else"))
        self.assertEqual((counts["added"], counts["gone"]), (1, 1))

    def test_failed_or_skipped_source_keeps_events(self):
        self.go(show())
        self.go(error="site down")
        self.go(skipped="no key")
        self.assertEqual(self.item()["status"], "active")

    def test_past_events_are_left_alone(self):
        self.go(show())
        self.go(now=NOW + timedelta(days=6))
        self.assertEqual(self.item()["status"], "active")

    def test_category_change_is_an_update(self):
        self.go(show())
        self.go(show(category="music"))
        self.assertEqual((self.item()["category"], self.item()["category_name"]), ("music", "Live Music"))

    def test_multi_day_run(self):
        run = show(start=date(2027, 1, 5))
        run.end = date(2027, 1, 24)
        self.go(run)
        self.assertEqual((self.item()["start"], self.item()["end"], self.item()["all_day"]),
                         ("2027-01-05", "2027-01-24", True))
        self.go(now=NOW + timedelta(days=3))  # still running, so dropping it counts
        self.assertEqual(self.item()["status"], "gone")


class FakeTable:
    def __init__(self):
        self.items, self.pages = {}, 0

    def scan(self, **query):
        self.pages += 1
        items = sorted(self.items.values(), key=lambda i: i["id"])
        start = query.get("ExclusiveStartKey", {}).get("id", "")
        page = [i for i in items if i["id"] > start][:2]  # tiny pages to test paging
        more = len([i for i in items if i["id"] > start]) > 2
        return {"Items": page, **({"LastEvaluatedKey": {"id": page[-1]["id"]}} if more else {})}

    def batch_writer(self):
        table = self

        class Batch:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def put_item(self, Item):
                assert None not in Item.values()
                table.items[Item["id"]] = Item

        return Batch()


class DynamoStoreTest(unittest.TestCase):
    def test_round_trip_with_paging(self):
        table = FakeTable()
        store = DynamoStore("t", table)
        events = [show(str(n)) for n in range(5)]
        save(store, CONFIG, [SourceResult("club", events)], NOW)
        self.assertEqual(len(store.load()), 5)
        self.assertGreater(table.pages, 2)
        self.assertNotIn("end", next(iter(table.items.values())))  # None fields left out


class GeoTest(unittest.TestCase):
    def test_locate_prefers_source_then_config_then_lookup(self):
        from social_calendar.geo import LocalPlaces, locate, miles, street_address

        self.assertEqual(street_address("Goofs, 432 McGrath Hwy, Somerville, MA"), "432 McGrath Hwy, Somerville, MA")
        self.assertIsNone(street_address("TD Garden"))
        with tempfile.TemporaryDirectory() as folder:
            cache = LocalPlaces(Path(folder) / "p.json")
            given = show("1"); given.geo = (1.0, 2.0)
            fixed = show("2"); fixed.venue = "TD Garden"
            looked = show("3"); looked.venue = "Club, 1 Main St, Boston, MA"
            unknown = show("4"); unknown.venue = "Somewhere"
            calls = []

            def lookup(address):
                calls.append(address)
                return (42.0, -71.0)

            config = {"places": {"TD Garden": {"lat": 42.366, "lon": -71.062}}}
            towns = []
            town = lambda point: towns.append(point) or "Faraway"
            counts = locate([given, fixed, looked, unknown], config, cache, lookup, town)
            self.assertEqual([e.geo for e in (given, fixed, looked, unknown)],
                             [(1.0, 2.0), (42.366, -71.062), (42.0, -71.0), None])
            self.assertEqual(counts, {"found": 3, "missing": 1})
            again = show("5"); again.venue = "Club, 1 Main St, Boston, MA"
            locate([again], config, cache, lookup, town)
            self.assertEqual(len(calls), 1)  # cached
            # TD Garden is inside Boston's outlines; the others ask for a town once each.
            self.assertEqual((fixed.city, fixed.neighborhood), ("Boston", "West End"))
            self.assertEqual((looked.city, looked.neighborhood), ("Faraway", ""))
            self.assertEqual(len(towns), 2)  # (1, 2) and (42, -71); repeats cached
        self.assertAlmostEqual(miles((42.3601, -71.0589), (42.3876, -71.0995)), 2.9, delta=0.2)

    def test_neighborhoods_and_overrides(self):
        from social_calendar.geo import LocalPlaces, locate, neighborhood

        self.assertEqual(neighborhood((42.37956, -71.09363)), ("Somerville", "Union Square"))  # Goofs
        self.assertEqual(neighborhood((42.36354, -71.10114)), ("Cambridge", "Central Square"))  # Middle East
        self.assertEqual(neighborhood((42.34665, -71.09724)), ("Boston", "Fenway"))
        self.assertIsNone(neighborhood((42.3420, -71.1212)))  # Brookline: not covered
        with tempfile.TemporaryDirectory() as folder:
            room = show("1"); room.venue = "Middle East Upstairs, 472 Massachusetts Ave"; room.geo = (42.36354, -71.10114)
            config = {"neighborhoods": {"Middle East": "Central Sq (the club)"}}
            locate([room], config, LocalPlaces(Path(folder) / "p.json"), town=lambda p: None)
            self.assertEqual((room.city, room.neighborhood), ("Cambridge", "Central Sq (the club)"))
