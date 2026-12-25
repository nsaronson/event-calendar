"""Where venues are."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from social_calendar.model import Event, TZ

NOW = datetime(2027, 1, 10, 12, tzinfo=timezone.utc)


def show(uid="1", category="comedy", start=None, title="Show"):
    start = start or (NOW + timedelta(days=5)).astimezone(TZ)
    return Event("club", uid, title, start, "Club", "https://example.com", category=category)


class GeoTest(unittest.TestCase):
    def test_locate_prefers_source_then_config_then_lookup(self):
        from social_calendar.storage.places import LocalPlaces, locate, miles, street_address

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
        from social_calendar.storage.places import LocalPlaces, locate, neighborhood

        self.assertEqual(neighborhood((42.37956, -71.09363)), ("Somerville", "Union Square"))  # Goofs
        self.assertEqual(neighborhood((42.36354, -71.10114)), ("Cambridge", "Central Square"))  # Middle East
        self.assertEqual(neighborhood((42.34665, -71.09724)), ("Boston", "Fenway"))
        self.assertIsNone(neighborhood((42.3420, -71.1212)))  # Brookline: not covered
        with tempfile.TemporaryDirectory() as folder:
            room = show("1"); room.venue = "Middle East Upstairs, 472 Massachusetts Ave"; room.geo = (42.36354, -71.10114)
            config = {"neighborhoods": {"Middle East": "Central Sq (the club)"}}
            locate([room], config, LocalPlaces(Path(folder) / "p.json"), town=lambda p: None)
            self.assertEqual((room.city, room.neighborhood), ("Cambridge", "Central Sq (the club)"))
