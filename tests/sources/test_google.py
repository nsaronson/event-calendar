"""Showtimes and shows, as Google lists them."""
import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch

from social_calendar import main
from social_calendar.collecting.collect import merge_duplicates, run_source
from social_calendar.model import Event, SourceResult, TZ
from social_calendar.sources import google, helpers
from social_calendar.sources.helpers import Window


class GoogleShowtimesTest(unittest.TestCase):
    SOURCE = main.load_config()["sources"]["amc-assembly-row"]
    WINDOW = Window(datetime(2026, 12, 30, 12, tzinfo=timezone.utc), 270)

    def data(self, **changes):
        def film(name, *showing):
            return {"name": name, "showing": [{"time": times, "type": kind} for kind, times in showing]}
        return {"knowledge_graph": {"title": "AMC Assembly Row 12"}, "showtimes": [
            {"day": "Today", "movies": [film("Dune: Part Three", ("Standard", ["7:00pm", "12:15am"]), ("IMAX", ["7:00pm"]))]},
            {"day": "Tomorrow", "movies": [film("Werwulf", ("Dolby Cinema", ["9:30am"]))]},
            {"day": "Fri", "date": "Jan 1", "movies": [film("Werwulf", ("Standard", ["12:00pm"]))]}], **changes}

    def collect(self, *replies):
        asked = []
        def reply(url, **_):
            asked.append(url)
            return replies[len(asked) - 1]
        with patch.dict("os.environ", {"SERPAPI_API_KEY": "k"}), patch.object(google, "fetch_json", reply):
            return google.google_showtimes("amc", self.SOURCE, self.WINDOW), asked

    def test_times_and_formats(self):
        found, asked = self.collect(self.data())
        self.assertEqual(len(asked), 1)
        self.assertEqual([(e.title, e.start, e.details) for e in found], [
            ("Dune: Part Three", datetime(2026, 12, 30, 19, tzinfo=TZ), "Standard · IMAX"),
            ("Dune: Part Three", datetime(2026, 12, 31, 0, 15, tzinfo=TZ), "Standard"),
            ("Werwulf", datetime(2026, 12, 31, 9, 30, tzinfo=TZ), "Dolby Cinema"),
            ("Werwulf", datetime(2027, 1, 1, 12, tzinfo=TZ), "Standard")])
        self.assertEqual(len({e.key for e in found}), 4)

    def test_asks_again_then_fails(self):
        found, asked = self.collect(self.data(showtimes=[]), self.data())
        self.assertEqual((len(found), len(asked)), (4, 2))
        elsewhere = self.data(knowledge_graph={"title": "AMC Boston Common 19"})
        with self.assertRaises(ValueError):  # a failure, so saved showings stay
            self.collect(elsewhere, {"error": "Google hasn't returned any results for this query."})

    def test_needs_a_key(self):
        with patch.dict("os.environ", {"SERPAPI_API_KEY": ""}), self.assertRaises(helpers.Skip):
            google.google_showtimes("amc", self.SOURCE, self.WINDOW)


class GoogleEventsTest(unittest.TestCase):
    CONFIG = main.load_config()
    SOURCE = CONFIG["sources"]["mgm-music-hall"]
    WINDOW = Window(datetime(2026, 12, 24, 17, tzinfo=timezone.utc), 270)

    @staticmethod
    def listing(title, day, clock="8:00 PM", hall="MGM Music Hall at Fenway", kind="Concert"):
        return {"title": title, "type": kind, "venue": {"name": hall},
                "date": {"start_date": day, "when": f"{day}, {clock}" if clock else day}}

    def parse(self, *listed, before=()):
        return google.parse_google_events(self.SOURCE, list(listed), self.WINDOW.first, before)

    def test_dates_without_times(self):
        found = self.parse(
            self.listing("Gov't Mule", "Dec 31", "9:00 AM"), self.listing("FLO", "Feb 12", "11:00 PM"),
            self.listing("Dylan Scott", "Feb 7", "3:00 AM"),  # the evening of the 6th
            self.listing("The Xscape Room Tour", "Jan 23"), self.listing("Xscape Tickets", "Jan 23", None),
            self.listing("Elsewhere", "Jan 5", hall="Paradise Rock Club"), self.listing("Undated", ""),
            self.listing("MGM Music Hall Tickets", "Jan 6"), self.listing("Return to MGM Music Hall", "Jan 7"), {"title": "Nothing else"})
        self.assertEqual([(s["title"], s["day"]) for s in found], [
            ("Gov't Mule", "2026-12-31"), ("Xscape", "2027-01-23"), ("Dylan Scott", "2027-02-06"), ("FLO", "2027-02-12")])

    def test_two_acts_a_day_and_steady_names(self):
        first = self.parse(self.listing("Dar Williams", "Dec 26"), self.listing("Mama Mia Sing-Along", "Dec 26", "12:00 PM"))
        self.assertEqual([s["title"] for s in first], ["Dar Williams", "Mama Mia Sing-Along"])
        again = self.parse(self.listing("Dar Williams with Guest", "Dec 26"), before=first)
        self.assertEqual(again, first[:1])  # same uid and title, though reworded

    def test_searches_once_a_week(self):
        asked, memory = [], {}
        def reply(url, **_):
            asked.append(url)
            return {"events_results": [self.listing("Styx", "Feb 21")]}
        def go(day, **changes):
            window = Window(datetime(2027, 1, day, 17, tzinfo=timezone.utc), 270)
            return [e.title for e in google.google_events("mgm", {**self.SOURCE, **changes, "_memory": memory}, window)]
        with patch.dict("os.environ", {"SERPAPI_API_KEY": "k"}), patch.object(google, "fetch_json", reply):
            for day, total in ((1, 2), (2, 2), (7, 2), (8, 4), (9, 4)):
                self.assertEqual((go(day), len(asked)), (["Styx"], total))
            go(9, searches=["changed"])
            self.assertEqual(len(asked), 5)

    def test_gives_way_to_a_timed_listing(self):
        def event(source, title, start, venue="City Winery, 80 Beverly St"):
            return Event(source, title, title, start, venue, "https://x.example")
        day, night = date(2027, 1, 23), datetime(2027, 1, 23, 19, 30, tzinfo=TZ)
        config = {"sources": {"google": {"type": "google_events"}, "own": {"type": "tribe"}}}
        results = [SourceResult("google", [event("google", "The Smithereens", day), event("google", "Drag Brunch", day)]),
                   SourceResult("own", [event("own", "The Smithereens & John Wesley Harding", night)])]
        self.assertEqual(merge_duplicates(results, config), 1)
        self.assertEqual([[e.title for e in r.events] for r in results], [["Drag Brunch"], ["The Smithereens & John Wesley Harding"]])

    def test_year(self):
        for text, today, want in [("Dec 20", date(2026, 12, 24), date(2026, 12, 20)), ("Dec 1", date(2026, 12, 24), date(2027, 12, 1)),
                                  ("Dec 31", date(2027, 1, 2), date(2027, 12, 31)), ("Feb 29", date(2027, 12, 1), date(2028, 2, 29)),
                                  ("Soon", date(2027, 1, 2), None)]:
            self.assertEqual(google.coming_date(text, today), want)

    def run_with(self, *replies):
        with patch.dict("os.environ", {"SERPAPI_API_KEY": "k"}), patch.object(google, "fetch_json", side_effect=replies):
            return run_source("mgm-music-hall", self.CONFIG, self.WINDOW)

    def test_shown_though_untimed(self):
        result = self.run_with({"events_results": [self.listing("Styx", "Feb 21")]},
                               {"events_results": [self.listing("Styx", "Feb 21"), self.listing("Guster", "Feb 27")]})
        self.assertEqual([(e.title, e.timed, e.category) for e in result.events], [("Styx", False, "music"), ("Guster", False, "music")])
        self.assertTrue(self.run_with({"error": "no results"}, {}).error)  # a failure, so saved shows stay

    def test_needs_a_key(self):
        with patch.dict("os.environ", {"SERPAPI_API_KEY": ""}), self.assertRaises(helpers.Skip):
            google.google_events("mgm", self.SOURCE, self.WINDOW)
