import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from social_calendar import api
from social_calendar.storage import events
from social_calendar.website import category_fixes
from social_calendar.collecting.collect import load_config
from social_calendar.storage.events import save
from social_calendar.model import TZ, Event, SourceResult
from tests import test_api


class TagTest(unittest.TestCase):
    setUp, tearDown, call = test_api.ApiTest.setUp, test_api.ApiTest.tearDown, test_api.ApiTest.call

    def test_correcting_a_show(self):
        now, config = datetime.now(TZ), load_config()

        def sync(days=(3, 10)):
            found = [Event("src", str(n), "Puzzle Swap", now + timedelta(days=n), "The Den, 1 Oak St", "https://x.example", category="comedy") for n in days]
            found.append(Event("src", "x", "Puzzle Swap", now + timedelta(days=4), "Elsewhere", "https://x.example", category="comedy"))
            return save(self.events, {**config, "tags": category_fixes.load(self.flags)}, [SourceResult("src", events=found)], now, only={"src"})

        def shown():
            return {(e["venue"][:8], e["start"][:10]): (e["category"], e["auto_category"]) for e in self.call("GET", "/api/events")[1]["events"] if e["source"] == "src"}

        def day(n):
            return (now + timedelta(days=n)).isoformat()[:10]

        sync()
        one = next(e["id"] for e in self.events.load().values() if e["source"] == "src" and e["venue"] == "The Den, 1 Oak St")
        status, data = self.call("POST", "/api/tag", {"id": one, "category": "games"})
        self.assertEqual((status, len(data["ids"])), (200, 2))
        wanted = {("The Den,", day(3)): ("games", "comedy"), ("The Den,", day(10)): ("games", "comedy"), ("Elsewher", day(4)): ("comedy", None)}
        self.assertEqual(shown(), wanted)
        sync((3, 10, 17))  # the daily update keeps it, and gives it to new dates
        self.assertEqual(shown(), {**wanted, ("The Den,", day(17)): ("games", "comedy")})
        self.call("POST", "/api/tag", {"id": one, "category": "music"})
        self.assertEqual(shown()[("The Den,", day(17))], ("music", "comedy"))
        self.assertEqual(self.call("POST", "/api/tag", {"id": one, "category": ""})[0], 200)
        self.assertEqual(set(shown().values()), {("comedy", None)})
        sync()
        self.assertEqual(set(shown().values()), {("comedy", None)})
        self.assertEqual(self.call("POST", "/api/tag", {"id": one, "category": "nope"})[0], 400)
        self.assertEqual(self.call("POST", "/api/tag", {"id": "0" * 40, "category": "games"})[0], 404)
