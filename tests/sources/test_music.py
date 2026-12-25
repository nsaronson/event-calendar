"""Readers for the clubs, concert halls and presenters."""
import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch

from social_calendar.collecting.collect import merge_duplicates
from social_calendar.model import Event, SourceResult, TZ
from social_calendar.sources import music
from social_calendar.sources.helpers import Window
from tests.sources import patch_fetch

NOW = datetime(2027, 1, 10, 12, tzinfo=timezone.utc)
WINDOW = Window(NOW, 100)


class FenwayTest(unittest.TestCase):
    def test_date_lists(self):
        from datetime import date

        days = music.parse_date_list("May 29-30, June 1-2 & June 21-22, 2027")
        self.assertEqual(len(days), 6)
        self.assertEqual((days[0], days[-1]), (date(2027, 5, 29), date(2027, 6, 22)))
        self.assertEqual(music.parse_date_list("July 27, 2027"), [date(2027, 7, 27)])

    def test_reads_title_dates_and_time(self):
        index = '<a href="/redsox/tickets/concerts/band">x</a>'
        page = ('<meta property="og:title" content="The Band | Boston Red Sox">'
                "<nav>Other Act at Fenway Park July 4, 2027</nav><h1>The Band: Tour</h1>"
                "<p>The Band at Fenway Park May 29-30, 2027 Doors: 5 p.m. | Show time: 6:30 p.m.</p>")
        with patch_fetch(music, lambda url: index), \
                patch.object(music, "fetch_all", lambda urls: [page]):
            found = music.fenway_concerts("fenway", {}, WINDOW)
        self.assertEqual([(e.source, e.title, e.start.day, e.start.hour, e.start.minute) for e in found],
                         [("fenway", "The Band", 29, 18, 30), ("fenway", "The Band", 30, 18, 30)])


class ClubsTest(unittest.TestCase):
    def test_tunehatch_public_shows(self):
        reply = {"success": True, "pagination": {"total": 2}, "data": [
            {"id": "a", "name": "Dancehall - TIX ON EVENTBRITE", "startsAt": "2027-01-16T03:00:00Z",
             "endsAt": "2027-01-16T07:00:00Z", "published": True, "private": False, "slug": "dancehall",
             "venueName": "Cantab Underground", "streetAddress": "738 Massachusetts Ave", "minAge": 21,
             "venueLatitude": 42.36, "venueLongitude": -71.1},
            {"id": "b", "name": "Secret", "startsAt": "2027-01-17T03:00:00Z", "published": True,
             "private": True, "slug": "secret"},
        ]}
        asked = []
        with patch.object(music, "fetch_json", lambda url: asked.append(url) or reply):
            found = music.tunehatch("cantab", {"venue_ids": ["v1"], "address": "738 Mass Ave"}, WINDOW)
        [e] = found
        self.assertEqual((e.title, e.start.hour, e.end.hour, e.url, e.geo, e.details),
                         ("Dancehall", 22, 2, "https://tunehatch.com/shows/dancehall", (42.36, -71.1), "21+"))
        self.assertIn("private=false", asked[0])

    def test_passim(self):
        page = """{title: "Ain\\'t \\"It\\" Fun",postID: "1",start: "2027-01-20T19:30:00+0000",date: "2027-01-20",
          link: "https://p.test/a/",showtime: "7:30PM",categories: "Folk,Holiday"},
          {title: "Duo at Arrow Street Arts",date: "2027-01-21",link: "https://p.test/b/",showtime: "7PM",categories: ""}"""
        first, away = music.parse_passim("passim", page, WINDOW)
        self.assertEqual((first.title, first.start.hour, first.start.minute, first.details), ("Ain't \"It\" Fun", 19, 30, "Folk, Holiday"))
        self.assertTrue(away.venue.startswith("Arrow Street Arts"))
        with self.assertRaises(ValueError):
            music.parse_passim("passim", "<html>redesigned</html>", WINDOW)

    def test_sinclair_uses_show_time_and_remembers_it(self):
        listing = """<div class="entry clearfix"><h3 class="t"><a href="https://s.test/events/detail/9">Band &amp; Co</a></h3>
          <span class="date"> Wed, Jan 20, 2027 </span><span class="time">Doors 7:00 PM</span><span class="age">18 & Over</span></div>"""
        detail = '<label class="event_time">Time</label> <span>8:00 PM</span>'
        memory = {}
        with patch_fetch(music, side_effect=[listing, detail]):
            (event,) = music.sinclair("sinclair", {"_memory": memory}, WINDOW)
        self.assertEqual((event.title, event.start.hour), ("Band & Co", 20))
        with patch_fetch(music, side_effect=[listing]) as again:  # the show's page isn't read twice
            (event,) = music.sinclair("sinclair", {"_memory": memory}, WINDOW)
        self.assertEqual((event.start.hour, again.call_count), (20, 1))


class CrystalBallroomTest(unittest.TestCase):
    @staticmethod
    def card(slug, title, day, times, extra=""):
        return (f'<article id="event-1" class="event"><h2 class="entry-title"><a href="https://c.example/events/{slug}/" rel="bookmark">{title}</a></h2>'
                f'<div class="event-meta"> <span> {day} </span> <span> {times} </span> <span> All Ages </span></div>'
                f'<div class="event-link">{extra}</div></article>')

    def test_listing(self):
        page = '<div id="event-listings">' + "".join([
            self.card("saha", "Global Arts Live Presents: SAHA GNAWA", "Sat, Feb 6, 2027", 'Show 8:00 pm <span class="meta-divider"></span> Doors 7:00 pm'),
            self.card("fest", "NICE, a fest", "Fri, Mar 5, 2027", "Show <span></span> Doors"),
            self.card("off", "Gone Band", "Sun, Feb 7, 2027", "Show 8:00 pm", "Cancelled"),
            self.card("old", "Old Band", "Sat, Jan 2, 2027", "Show 8:00 pm")]) + "</div></main>"
        saha, fest = music.parse_crystal_ballroom("cb", {"title_drop": ["^Global Arts Live presents:?"]}, page, WINDOW)
        self.assertEqual((saha.title, saha.start, saha.details), ("Saha Gnawa", datetime(2027, 2, 6, 20, tzinfo=TZ), "Doors 7:00 pm · All Ages"))
        self.assertEqual((fest.title, fest.start), ("NICE, a fest", date(2027, 3, 5)))  # time not announced

    def test_same_time_as_the_theatre_downstairs(self):
        when, spot = datetime(2027, 1, 16, 20, tzinfo=TZ), (42.39669, -71.12245)
        def show(source, title, venue):
            return Event(source, title, title, when, venue, "https://x.example", geo=spot)
        rows = [SourceResult("a", [show("a", "Oso Oso", "Crystal Ballroom, 55 Davis Square")]),
                SourceResult("b", [show("b", "Dakhabrakha", "Somerville Theatre, 55 Davis Square")])]
        self.assertEqual(merge_duplicates(rows, {"sources": {}}), 0)


class PresentersTest(unittest.TestCase):
    """Global Arts Live, and Handel and Haydn."""

    @staticmethod
    def times(*values):
        return "".join(f'<span class="date-display-single" property="dc:date" content="{v}">x</span>' for v in values)

    def row(self, number, title, venue, *times, body="Songs from afar... "):
        return f"""<li class="views-row views-row-1"><a class="event-links" href="/content/event_page/{number}/">{title}</a>
          {self.times(*times)}<a href="/content/venue/hall">{venue}</a>
          <div class="views-field views-field-body"> <span class="field-content">{body}<a href="/x">MORE</a></span></div></li>"""

    def test_global_arts_live_reads_runs_once(self):
        first, middle, last = "2027-01-21T20:00:00-05:00", "2027-01-22T20:00:00-05:00", "2027-01-23T15:00:00-05:00"
        page = (self.row(1, "THE BAND OF GOLD", "Old Hall", "2027-01-20T19:30:00-05:00")
                + self.row(2, "LEAPERS", "New Hall", first, last, body="A dance company ")
                + self.row(3, "GONE", "Old Hall", "2027-01-20T19:30:00-05:00", body="CANCELLED "))
        settings = {"_memory": {}, "venues": {"Old Hall": "Old Hall, 1 Main St, Somerville, MA"}}
        with patch_fetch(music, side_effect=[page, self.times(first, middle, last)]):
            band, *run = music.global_arts_live("g", settings, WINDOW)
        self.assertEqual((band.title, band.start.hour, band.start.minute, band.venue, band.details, band.category),
                         ("The Band of Gold", 19, 30, "Old Hall, 1 Main St, Somerville, MA", "Songs from afar...", ""))
        self.assertEqual([(e.day.day, e.start.hour, e.category) for e in run], [(21, 20, "theater"), (22, 20, "theater"), (23, 15, "theater")])
        with patch_fetch(music, side_effect=[page]) as again:
            self.assertEqual(len(music.global_arts_live("g", settings, WINDOW)), 4)
        self.assertEqual(again.call_count, 1)

    def test_global_arts_live_unreadable_run_and_redesign(self):
        page = self.row(2, "Leapers", "New Hall", "2027-01-21T20:00:00-05:00", "2027-01-23T15:00:00-05:00")
        with patch_fetch(music, side_effect=[page, OSError("down")]):
            self.assertEqual(len(music.global_arts_live("g", {}, WINDOW)), 2)  # the two listed dates
        with self.assertRaises(ValueError):
            music.parse_global_arts_live("<html>redesigned</html>")

    def test_handel_haydn(self):
        page = """<h1 class="entry-title"><strong>SPRING&#8217;S RETURN</strong></h1><h6>Location</h6> <p>Big Hall</p>
          <h6>Dates</h6><p>Friday, March 19, 2027 at 7:30pm<br />Saturday, March 20, 2027 at 3pm<br/>Sunday, March 21, 2026 at 3:00pm</p><h6>Program</h6>"""
        found = music.parse_handel_haydn("h", "https://h.test/concerts/26-27/spring/", page, {"venues": {"Big Hall": "Big Hall, 2 Main St"}}, WINDOW)
        self.assertEqual([(e.title, e.day.day, e.start.hour, e.start.minute, e.venue) for e in found],
                         [("Spring’s Return", 19, 19, 30, "Big Hall, 2 Main St"), ("Spring’s Return", 20, 15, 0, "Big Hall, 2 Main St")])
        self.assertEqual(music.parse_handel_haydn("h", "u", "<h1>Choir</h1>", {}, WINDOW), [])
