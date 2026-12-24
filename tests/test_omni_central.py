"""The Mugar Omni Theater and Central Square Theater readers."""
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from social_calendar import main, sources
from social_calendar.model import TZ
from social_calendar.sources import Window

SOURCES = main.load_config()["sources"]
WINDOW = Window(datetime(2026, 12, 24, 12, tzinfo=timezone.utc), 270)


def at(*when):
    return datetime(*when, tzinfo=TZ)


class OmniTest(unittest.TestCase):
    def collect(self, data):
        asked = []
        with patch.object(sources, "fetch_json", lambda url: asked.append(url) or data):
            found = sources.ticketure("omni", SOURCES["mugar-omni"], WINDOW)
        self.assertEqual(len(asked), 1)
        self.assertIn("category._in=Omni+Hollywood", asked[0])
        return found

    def test_only_feature_films(self):
        def rows(*items):
            return {"_data": list(items)}

        def showing(uid, show, start, end, sold_out=False):
            return {"id": uid, "event_template_id": show, "start_datetime": start, "end_datetime": end, "sold_out": sold_out}
        found = self.collect({
            "event_template": rows({"id": "dune", "name": "Dune: Part Three", "category": "Omni Hollywood"},
                                   {"id": "sky", "name": "Deep Sky", "category": "Omni Films"}),
            "ticket_group": rows({"id": "g1", "event_template_id": "dune"}, {"id": "g2", "event_template_id": "sky"}),
            "ticket_type": rows({"ticket_group_id": "g1", "currency_amount": "12"}, {"ticket_group_id": "g1", "currency_amount": "15"},
                                {"ticket_group_id": "g2", "currency_amount": "20"}),
            "event_session": rows(showing("past", "dune", "2026-12-19T00:00:00Z", "2026-12-19T03:00:00Z"),
                                  showing("a", "dune", "2026-12-26T22:00:00Z", "2026-12-27T01:00:00Z", True),
                                  showing("b", "dune", "2027-01-17T01:00:00Z", "2027-01-17T04:00:00Z"),
                                  showing("c", "sky", "2026-12-26T16:00:00Z", "2026-12-26T17:00:00Z"))})
        self.assertEqual([(e.uid, e.title, e.start, e.end, e.price, e.details) for e in found], [
            ("a", "Dune: Part Three", at(2026, 12, 26, 17), at(2026, 12, 26, 20), 15, "$15 · Sold out"),
            ("b", "Dune: Part Three", at(2027, 1, 16, 20), at(2027, 1, 16, 23), 15, "$15")])
        self.assertEqual(found[0].url, "https://tickets.mos.org/events/dune")

    def test_nothing_on_sale(self):
        self.assertEqual(self.collect({"event_template": {"_data": []}}), [])
        with self.assertRaises(KeyError):  # a changed site is a failure, not an empty season
            self.collect({"error": "gone"})


class CentralSquareTest(unittest.TestCase):
    URL = "https://www.centralsquaretheater.org/calendar/buy-tickets-to-working/"

    @staticmethod
    def performance(number, title, start, status="EventScheduled"):
        return '<script type="application/ld+json">' + json.dumps({
            "@type": "Event", "@id": f"event_{number}_0", "name": title, "startDate": start, "endDate": start,
            "eventStatus": f"https://schema.org/{status}"}) + "</script>"

    def collect(self, page, index=None):
        index = index if index is not None else (
            '<a href="http://www.centralsquaretheater.org/calendar/buy-tickets-to-working/">'
            '<a href="https://www.centralsquaretheater.org/calendar/buy-tickets-to-working/">')
        asked = []

        def fetch(url, **_):
            asked.append(url)
            return index if url.endswith("/shows-events/") else page
        with patch.object(sources, "fetch", fetch):
            found = sources.central_square("cst", SOURCES["central-square-theater"], WINDOW)
        self.assertEqual(asked[1:], [self.URL])
        return found

    def test_performances(self):
        found = self.collect(
            self.performance(1, "Working", "2027-4-1T19:30-5:00")  # their offset ignores daylight time
            + self.performance(2, "Working (captioned)", "2027-4-4T14:00-5:00")
            + self.performance(3, "Working", "2027-4-8T19:30-5:00", "EventCancelled")
            + self.performance(4, "Working", "2026-12-1T19:30-5:00"))
        self.assertEqual([(e.uid, e.title, e.start, e.details) for e in found], [
            ("event_1_0", "Working", at(2027, 4, 1, 19, 30), ""),
            ("event_2_0", "Working", at(2027, 4, 4, 14), "Captioned")])

    def test_a_changed_site_is_a_failure(self):
        with self.assertRaises(ValueError):
            self.collect("<p>redesigned</p>")
        with self.assertRaises(ValueError), patch.object(sources, "fetch", lambda url, **_: "<p>redesigned</p>"):
            sources.central_square("cst", SOURCES["central-square-theater"], WINDOW)


if __name__ == "__main__":
    unittest.main()
