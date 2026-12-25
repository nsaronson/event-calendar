"""Trivia nights, the ICA, the City of Somerville and Aeronaut."""
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from social_calendar.model import TZ
from social_calendar.sources import community
from social_calendar.sources.helpers import Window

NOW = datetime(2027, 1, 10, 12, tzinfo=timezone.utc)
WINDOW = Window(NOW, 100)


class TriviaTest(unittest.TestCase):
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
        with patch.object(community, "fetch_all", fake_all):
            found = community.trivianearme("t", settings, Window(NOW, 14))
        self.assertEqual({e.title for e in found}, {"Trivia at near"})
        self.assertTrue(all(e.start.weekday() == 1 and e.start.hour == 20 for e in found))


class IcaTest(unittest.TestCase):
    PAGE = """<div class="ds-1col node node-event view-mode-related clearfix">
      <a href="/calendar?event_type[]=free" rel="tag">Free</a>
      <h3 class="teaser-title"> <a href="https://www.icaboston.org/events/ica-free-thursday-night/"> ICA Free Thursday Night </a> </h3>
      <div class="event-date-display"> Thu, Jan 14, 2027, 5–9 PM </div>
      <div class="event-date-display"> Thu, Jan 21, 2027 </div></div>
    <div class="ds-1col node node-event view-mode-related clearfix">
      <a href="/calendar?event_type[]=ica-kids" rel="tag">ICA Kids</a>
      <h3 class="teaser-title"> <a href="https://www.icaboston.org/events/play-date/"> Play Date </a> </h3>
      <div class="event-date-display"> Sun, Jan 17, 2027, 11 AM–3 PM </div></div>"""

    def test_types_skip_and_free(self):
        settings = {"types": {"Free": "community"}, "skip": ["ICA Kids"]}
        [e] = community.parse_ica("ica", settings, self.PAGE, WINDOW)  # no-time date and kids event dropped
        self.assertEqual((e.title, e.start.hour, e.category, e.price), ("ICA Free Thursday Night", 17, "community", 0.0))

    def test_type_words_are_not_a_description(self):
        page = ('node-event view-mode-related <a href="/calendar?event_type[]=talks" rel="tag">Talks</a>'
                '<h3 class="teaser-title"><a href="https://a.test/talk">A Talk</a></h3><div class="event-date-display">Wed, Jan 20, 7 PM</div>')
        (event,) = community.parse_ica("ica", {}, page, WINDOW)
        self.assertEqual((event.text, event.about), ("Talks", ""))


class SomervilleTest(unittest.TestCase):
    def test_listing(self):
        page = """<div class="views-row"><a href="/events/2027/01/16/festivus" hreflang="en">Festivus</a>
          <time  datetime="2027-01-16T17:00:00Z">Sat</time> <time datetime="2027-01-16T19:00:00Z">Sat</time>
          <div class="views-field views-field-body"><div class="field-content">Airing of grievances</div></div></div>"""
        [(path, title, start, end, blurb)] = community.parse_somerville_list(page)
        self.assertEqual((title, start.astimezone(TZ).hour, end.astimezone(TZ).hour, blurb), ("Festivus", 12, 14, "Airing of grievances"))


class AeronautTest(unittest.TestCase):
    AERONAUT = {"page": "https://a.test/#events", "location": "somerville", "venue": "Aeronaut Brewing Company, 14 Tyler St",
                "skip": ["closed"], "types": {"music": "music", "trivia": "trivia"}, "series": {"INDIE TRIVIA": "Indie Trivia at Aeronaut"}}

    @staticmethod
    def aeronaut_row(name, day, start="20:00", end="22:00", kind="music", **more):
        return {"name": name, "date": day, "start": start, "end": end, "category": kind, "venue_slug": "somerville",
                "description": "", "extlink": "", "tickets": "", **more}

    def test_aeronaut_calendar(self):
        row = self.aeronaut_row
        rows = [
            row("The Placeholders ", "2027-01-17", "14:30", "17:30", extlink="https://band.test/", description="Folk\n\nand &amp; more"),
            row("INDIE TRIVIA with Pat!", "2027-01-19", kind="trivia", description="Every Tuesday"),
            row("Drag Party", "2027-01-22", "21:00", "01:00", kind="ticketed", tickets="https://www.eventbrite.com/e/x-tickets-12?aff=z"),
            row("Singles Night", "2027-01-23", kind="ticketed", extlink="https://www.eventbrite.com/e/13?aff=z"),
            row("No Time Yet", "2027-01-24", "", ""),
            row("Closed for a Holiday", "2027-01-25", kind="closed"),
            row("Elsewhere", "2027-01-26", venue_slug="allston"),
            row("Last Week", "2027-01-02"),
            row("Next Winter", "2027-12-02"),
        ]
        with patch.object(community, "fetch_json", return_value=rows):
            found = community.aeronaut("a", {**self.AERONAUT, "url": "https://a.test/events.json"}, WINDOW)
        band, quiz, drag, singles, untimed = found
        self.assertEqual((band.title, band.start, band.end), ("The Placeholders", datetime(2027, 1, 17, 14, 30, tzinfo=TZ), datetime(2027, 1, 17, 17, 30, tzinfo=TZ)))
        self.assertEqual((band.url, band.details, band.category), ("https://a.test/#events", "Folk and & more", "music"))
        self.assertEqual((quiz.title, quiz.details, quiz.category), ("Indie Trivia at Aeronaut", "with Pat! Every Tuesday", "trivia"))
        self.assertEqual((drag.url, drag.category, drag.end), ("https://www.eventbrite.com/e/x-tickets-12", "", datetime(2027, 1, 23, 1, tzinfo=TZ)))
        self.assertEqual(singles.url, "https://www.eventbrite.com/e/13")
        self.assertFalse(untimed.timed)  # so the site hides it

    def test_aeronaut_keeps_its_id_when_the_host_or_time_changes(self):
        first, second = (community.parse_aeronaut("a", self.AERONAUT, [self.aeronaut_row(name, "2027-01-19", start)], WINDOW)[0]
                         for name, start in (("INDIE TRIVIA with Pat!", "20:00"), ("INDIE TRIVIA with Sam!", "19:30")))
        self.assertEqual(first.key, second.key)

    def test_aeronaut_layout_change_is_an_error(self):
        for rows in ({"events": []}, [], [{"title": "Band"}], [self.aeronaut_row("X", "2027-01-19", venue_slug="allston")]):
            with self.assertRaisesRegex(ValueError, "Aeronaut"):
                community.parse_aeronaut("a", self.AERONAUT, rows, WINDOW)
