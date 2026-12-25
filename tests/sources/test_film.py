"""Readers for the movie theaters."""
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from social_calendar import main
from social_calendar.model import TZ
from social_calendar.sources import film
from social_calendar.sources.helpers import Window
from tests.sources import patch_fetch

NOW = datetime(2027, 1, 10, 12, tzinfo=timezone.utc)
WINDOW = Window(NOW, 100)
SOURCES = main.load_config()["sources"]
SEASON = Window(datetime(2026, 12, 24, 12, tzinfo=timezone.utc), 270)


def at(*when):
    return datetime(*when, tzinfo=TZ)


class FilmTest(unittest.TestCase):
    def test_coolidge_film_page(self):
        page = """<h1 class="title">Paper Tiger (2026)</h1>
        <span class="film-program__title">New Release</span>
        <div class="node__content"><div class="film-showtime-list">
          <div class="datepicker"><span class="datepicker__date">1/9</span></div>
          <span class="showtime-ticket__time">7:00pm</span>
          <div class="datepicker"><span class="datepicker__date">1/12</span></div>
          <span class="showtime-ticket__time">4:05pm</span><span class="showtime-ticket__time">9:30pm</span>
        </div></section>"""
        found = film.parse_coolidge_film("coolidge", "/films/paper-tiger", page, WINDOW)
        self.assertEqual([e.start.strftime("%m-%d %H:%M") for e in found], ["01-12 16:05", "01-12 21:30"])
        self.assertEqual((found[0].title, found[0].details), ("Paper Tiger (2026)", "New Release"))

    THEATRE = """<article id="post-1" class="post-1 wp_theatre_prod category-{kind}">
        <span>Duration: 120</span><div class="production-synopis"><p>Folk quartet
        in concert</p></div><!-- .entry-content --></article>
        <script type="application/ld+json">[{dates}]</script>
        <div class="wpt_listing wpt_context_production_events">{tickets}</div></main>"""

    def theatre(self, kind, title, showings):
        """showings: (ISO start, date as listed, time as listed, room, status)"""
        dates = ",".join('{"@type": "Event", "name": "%s", "startDate": "%s", "text": "a\nb"}' % (title, s[0]) for s in showings)
        tickets = "".join(
            f'<div class="wp_theatre_event"><div class="wp_theatre_event_date wp_theatre_event_startdate">{day}</div>'
            f'<div class="wp_theatre_event_time wp_theatre_event_starttime">{time}</div><div class="wp_theatre_event_venue"> {room}</div>'
            f'<div class="wp_theatre_event_remark">35mm</div><span class="x wp_theatre_event_tickets_status_{status}"></span></div>'
            for _, day, time, room, status in showings if day)
        page = self.THEATRE.replace("{kind}", kind).replace("{dates}", dates).replace("{tickets}", tickets)
        return film.parse_wp_theatre("st", {"venue": "Somerville Theatre"}, "https://t.example/production/x/", page, WINDOW)

    def test_wp_theatre_film(self):
        found = self.theatre("movie", "Werwulf", [
            ("2026-11-01T19:00", "", "", "", ""),  # over: only in the structured data
            ("2027-01-15T14:00", "Friday January 15", "2:00 pm", "Cinema 2", "soldout"),
            ("2027-01-15T14:00", "Friday January 15", "2:00 pm", "Cinema 3", "onsale"),
            ("2027-01-16T19:15", "Saturday January 16", "7:15 pm", "Cinema 3", "soldout"),
            ("2027-01-17T19:15", "Sunday January 17", "7:15 pm", "Cinema 3", "cancelled")])
        self.assertEqual([(e.start.strftime("%m-%d %H:%M"), e.details) for e in found],
                         [("01-15 14:00", "35mm · Cinema 2 · Cinema 3"), ("01-16 19:15", "35mm · Cinema 3 · Sold out")])
        self.assertEqual((found[0].category, found[0].end.hour, found[0].start.tzinfo), ("film", 16, TZ))

    def test_wp_theatre_live_show(self):
        [e] = self.theatre("live-show", "DAKHABRAKHA", [("2027-01-29T20:00", "Friday January 29", "8:00 pm", "", "onsale")])
        self.assertEqual((e.title, e.category, e.text), ("Dakhabrakha", "", "Folk quartet in concert"))

    def test_wp_theatre_unreadable_page_fails(self):
        # Rather than looking like every date was cancelled.
        feed = "<rss><item><title>X</title><link>https://t.example/production/x/</link></item></rss>"
        with patch_fetch(film, side_effect=[feed, "<html>Checking your browser</html>"]):
            with self.assertRaises(ValueError):
                film.wp_theatre("st", {"url": "https://t.example", "venue": "T"}, WINDOW)

    def test_harvard_film_archive(self):
        page = """<div class="grid-3 m-calendar__spot--event event"><a href="/calendar/tale-of-cinema-2027-01" class="event__link"></a>
          <div class="event__series"> The Seasons of Hong Sangsoo </div>
          <div class="event__time"><time datetime="2027-01-16 20:45:00"><span>8:45 pm</span></time></div>
          <h5 class="event__title">Tale of Cinema</h5><div class="event__info"> Directed by Hong Sangsoo, 2005 </div>
          <span class="tooltip">Screening on Film</span></div>"""
        [e] = film.parse_hfa("hfa", page, WINDOW)
        self.assertEqual((e.title, e.start.hour, e.details), ("Tale of Cinema", 20, "Directed by Hong Sangsoo, 2005 · Screening on Film"))


class OmniTest(unittest.TestCase):
    def collect(self, data):
        asked = []
        with patch.object(film, "fetch_json", lambda url: asked.append(url) or data):
            found = film.ticketure("omni", SOURCES["mugar-omni"], SEASON)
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
