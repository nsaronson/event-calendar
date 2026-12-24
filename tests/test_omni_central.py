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
    DUNE, SKY = "01a01ba3-25bc-343f-cc6c-0bab623cb8d9", "019a119b-523e-d27e-c1d9-24917db467b2"

    @staticmethod
    def card(path, title, when):
        return {"event_listing": f'<a href="{path}" class="listing-item__image"></a><div class="field field--name-field-date-time-info '
                                 f'field__item">{when}</div><h3 class="x"><a href="{path}">{title}</a></h3>'}

    @staticmethod
    def film(ticket, price):
        link = f'<a href="https://tickets.mos.org/events/{ticket}">Get Tickets</a>' if ticket else ""
        return ('<nav><a href="https://tickets.mos.org/events/7d164ead-0efd-ecae-8389-1627a51d4b31">Exhibit Halls</a></nav>'
                f'<main role="main">{link}<h3 class="ui">Price</h3> <span class="ui">{price}</span></main>')

    @staticmethod
    def showing(uid, start, end, sold_out=False):
        return {"id": uid, "start_datetime": start, "end_datetime": end, "sold_out": sold_out}

    def collect(self, cards):
        pages = {"dune": self.film(self.DUNE, "$15"), "deep-sky": self.film(self.SKY, "$2-10"), "soon": self.film("", "$15")}
        times = {
            self.DUNE: [self.showing("a", "2026-12-26T22:00:00Z", "2026-12-27T01:00:00Z", True),
                        self.showing("b", "2027-01-17T01:00:00Z", "2027-01-17T04:00:00Z")],
            self.SKY: [self.showing("c", "2026-12-26T16:00:00Z", "2026-12-26T17:00:00Z"),
                       self.showing("d", "2027-01-20T16:00:00Z", "2027-01-20T17:00:00Z")],
        }

        def fetch(url, **_):
            if "/event-listing/" in url:
                page = int(url.rsplit("page=", 1)[1])  # one film to a page
                return json.dumps({"pager": {"total_pages": len(cards)}, "results": cards[page:page + 1]})
            if "tickets.mos.org" in url:
                return json.dumps({"event_session": {"_data": times[url.split("/events/")[1].split("/")[0]]}})
            return pages[url.rsplit("/", 1)[1]]
        with patch.object(sources, "fetch", fetch), patch.object(sources, "fetch_json", lambda url, **k: json.loads(fetch(url))):
            return sources.omni("omni", SOURCES["mugar-omni"], WINDOW)

    def test_films(self):
        found = self.collect([self.card("/visit/omni/deep-sky", "Deep Sky", "Daily"),
                              self.card("/visit/omni/dune", "Dune: Part Three", "Opening December 18"),
                              self.card("/visit/omni/soon", "Not on Sale Yet", "Opening March 5")])
        self.assertEqual([(e.uid, e.title, e.start, e.end) for e in found], [
            ("c", "Deep Sky", at(2026, 12, 26, 11), at(2026, 12, 26, 12)),  # daily: "d" is over two weeks off
            ("a", "Dune: Part Three", at(2026, 12, 26, 17), at(2026, 12, 26, 20)),
            ("b", "Dune: Part Three", at(2027, 1, 16, 20), at(2027, 1, 16, 23))])
        self.assertEqual([(e.price, e.details) for e in found], [(10, "$2-10"), (15, "$15 · Sold out"), (15, "$15")])
        self.assertEqual(found[1].url, "https://www.mos.org/visit/omni/dune")

    def test_no_films_is_a_failure(self):
        with self.assertRaises(ValueError):
            self.collect([{"event_listing": "<p>redesigned</p>"}])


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
