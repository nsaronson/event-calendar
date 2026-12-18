import os
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from social_calendar import sources
from social_calendar.collect import categorise, load_config, run_source
from social_calendar.model import Event
from social_calendar.sources import Window

NOW = datetime(2027, 1, 10, 12, tzinfo=timezone.utc)
WINDOW = Window(NOW, 100)


def event(title, text=""):
    return Event("s", "1", title, NOW, "v", "https://example.com", text=text)


class CategoryTest(unittest.TestCase):
    config = load_config()
    mixed = {"classify": True, "category": "other"}

    def check(self, expected, title, text=""):
        self.assertEqual(categorise(event(title, text), self.mixed, self.config), expected)

    def test_keywords(self):
        self.check("comedy", "Jane Doe", "A comedian with a new album")
        self.check("music", "Jane Doe", "Her third album, with a full band")
        self.check("other", "An Evening with Jane Doe")
        self.check("other", "A Rocket Scientist")  # "rock" must match whole words

    def test_override(self):
        self.check("other", "The Jokers of Magic", "comedy comedy comedy")


class SourceTest(unittest.TestCase):
    def run_with(self, found=None, error=None, **settings):
        config = {
            "sources": {"s": {"type": "jsonld", "category": "comedy", **settings}},
            "categories": {"comedy": {"name": "Comedy"}},
            "exclude": ["parking"],
        }

        def fake(*_):
            if error:
                raise error
            return found

        with patch.dict("social_calendar.collect.SOURCE_TYPES", {"jsonld": fake}):
            return run_source("s", config, WINDOW)

    def test_empty_is_a_failure_unless_allowed(self):
        self.assertTrue(self.run_with([]).error)
        self.assertTrue(self.run_with([], allow_empty=True).ok)

    def test_errors_are_contained(self):
        self.assertIn("boom", self.run_with(error=ValueError("boom")).error)

    def test_ticketmaster_without_key_is_skipped(self):
        with patch.dict(os.environ, clear=True), self.assertRaises(sources.Skip):
            sources.ticketmaster("t", {"venue_names": ["X"]}, WINDOW)

    def test_ticketmaster(self):
        def item(uid, name, **start):
            return {
                "id": uid, "name": name, "url": "https://example.com",
                "dates": {"start": {"localDate": "2027-02-01", **start}, "status": {"code": "onsale"}},
                "classifications": [{"segment": {"name": "Music"}, "genre": {"name": "Rock"}}],
                "_embedded": {"venues": [{"id": "V1", "name": "Orpheum Theatre"}]},
            }

        def reply(url, **_):
            query = parse_qs(urlparse(url).query)
            if "venues.json" in url:
                names = [("V1", "Orpheum Theatre", "Boston"), ("V2", "Orpheum Theatre", "Foxborough")]
                return {"_embedded": {"venues": [
                    {"id": i, "name": n, "city": {"name": c}} for i, n, c in names]}}
            self.assertEqual(query["venueId"], ["V1"])
            return {"page": {"totalPages": 1}, "_embedded": {"events": [
                item("a", "Band - VIP Package", localTime="20:00:00"),
                item("b", "Band", localTime="20:00:00"),
                item("c", "Later", localDate="2027-02-02", timeTBA=True),
            ]}}

        settings = {"venue_names": ["Orpheum Theatre"], "city": "Boston"}
        with patch.dict(os.environ, TICKETMASTER_API_KEY="k"), patch.object(sources, "fetch_json", reply):
            found = sources.ticketmaster("t", settings, WINDOW)
        self.assertEqual([(e.title, e.timed) for e in found], [("Band", True), ("Later", False)])


class NewSourceTest(unittest.TestCase):
    def test_date_lists(self):
        from datetime import date

        days = sources.parse_date_list("May 29-30, June 1-2 & June 21-22, 2027")
        self.assertEqual(len(days), 6)
        self.assertEqual((days[0], days[-1]), (date(2027, 5, 29), date(2027, 6, 22)))
        self.assertEqual(sources.parse_date_list("July 27, 2027"), [date(2027, 7, 27)])

    def test_weekly_dates_land_on_the_right_day(self):
        days = sources.weekly_dates("Thursday", Window(NOW, 14))
        self.assertEqual([d.weekday() for d in days], [3, 3])

    def test_trivia_keeps_only_nearby_towns(self):
        def bar(slug, street):
            return {"@type": "LocalBusiness", "@id": f"https://t/{slug}", "name": slug,
                    "address": {"streetAddress": street}}

        city = {"@graph": [bar("near", "1 Elm St, Somerville, MA 02143"),
                           bar("far", "2 Oak St, Quincy, MA 02169")]}
        night = {"@graph": [bar("near", "1 Elm St, Somerville, MA 02143"), {
            "@type": "Event", "name": "Trivia",
            "eventSchedule": [{"byDay": "https://schema.org/Tuesday", "startTime": "20:00"}]}]}

        def page(data):
            import json
            return f'<script type="application/ld+json">{json.dumps(data)}</script>'

        def fake_all(urls):
            return [page(night if u.startswith("https://t/") else city) for u in urls]

        settings = {"pages": ["boston"], "towns": ["Somerville"]}
        with patch.object(sources, "fetch_all", fake_all):
            found = sources.trivianearme("t", settings, Window(NOW, 14))
        self.assertEqual({e.title for e in found}, {"Trivia at near"})
        self.assertTrue(all(e.start.weekday() == 1 and e.start.hour == 20 for e in found))

    def test_broadway_runs(self):
        page = """<div class="engagement-card__content-lockup">
        <p class="engagement-card__performance-dates">Dec 27, 2026 - Jan 24, 2027</p>
        <h3><a href="https://b/x/">Show</a></h3><ul><li>Citizens Opera House</li></ul>"""
        with patch.object(sources, "fetch", lambda url: page):
            (show,) = sources.broadway_in_boston("b", {"theaters": ["Citizens Opera House"]}, WINDOW)
        self.assertEqual((str(show.start), str(show.end)), ("2026-12-27", "2027-01-24"))
        self.assertTrue(show.upcoming(NOW))  # still running on Jan 10


class FenwayTest(unittest.TestCase):
    def test_reads_title_dates_and_time(self):
        index = '<a href="/redsox/tickets/concerts/band">x</a>'
        page = ('<meta property="og:title" content="The Band | Boston Red Sox">'
                "<nav>Other Act at Fenway Park July 4, 2027</nav><h1>The Band: Tour</h1>"
                "<p>The Band at Fenway Park May 29-30, 2027 Doors: 5 p.m. | Show time: 6:30 p.m.</p>")
        with patch.object(sources, "fetch", lambda url: index), \
                patch.object(sources, "fetch_all", lambda urls: [page]):
            found = sources.fenway_concerts("fenway", {}, WINDOW)
        self.assertEqual([(e.source, e.title, e.start.day, e.start.hour, e.start.minute) for e in found],
                         [("fenway", "The Band", 29, 18, 30), ("fenway", "The Band", 30, 18, 30)])


class UnknownTimeTest(unittest.TestCase):
    def test_hidden_until_announced_but_runs_kept(self):
        from datetime import date

        tbd = Event("s", "1", "Game", date(2027, 2, 1), "v", "https://e.com")
        run = Event("s", "2", "Musical", date(2027, 2, 1), "v", "https://e.com", end=date(2027, 2, 9))
        timed = Event("s", "3", "Show", datetime(2027, 2, 1, 20, tzinfo=timezone.utc), "v", "https://e.com")
        config = {"sources": {"s": {"type": "jsonld", "category": "c"}}, "categories": {"c": {"name": "C"}}}
        with patch.dict("social_calendar.collect.SOURCE_TYPES", {"jsonld": lambda *_: [tbd, run, timed]}):
            kept = run_source("s", config, WINDOW).events
        self.assertEqual({e.title for e in kept}, {"Musical", "Show"})

    def test_hiding_everything_is_not_a_failure(self):
        from datetime import date

        tbd = Event("s", "1", "Trivia", date(2027, 2, 1), "v", "https://e.com")
        config = {"sources": {"s": {"type": "jsonld", "category": "c"}}, "categories": {"c": {"name": "C"}}}
        with patch.dict("social_calendar.collect.SOURCE_TYPES", {"jsonld": lambda *_: [tbd]}):
            result = run_source("s", config, WINDOW)
        self.assertTrue(result.ok)
        self.assertEqual(result.events, [])
