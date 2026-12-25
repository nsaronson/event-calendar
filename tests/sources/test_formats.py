"""Ticket sellers, website systems and page formats that many venues use."""
import os
import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from social_calendar.sources import formats, helpers
from social_calendar.sources.helpers import Window
from tests.sources import patch_fetch

ABOUT = "A clown and a cellist put on Hamlet in an hour, with the audience as the ghost."
NOW = datetime(2027, 1, 10, 12, tzinfo=timezone.utc)
WINDOW = Window(NOW, 100)


class JsonldTest(unittest.TestCase):
    def test_address_is_not_repeated(self):
        page = """<script type="application/ld+json">{"@type": "Event", "name": "Show", "startDate": "2027-02-01T20:00:00-05:00",
            "location": {"address": "5 Main St, Cambridge, MA"}}</script>"""
        for ours, shown in (("Club, 5 Main St, Cambridge, MA",) * 2, ("Club", "Club, 5 Main St, Cambridge, MA")):
            [found] = formats.parse_jsonld("s", {"url": "https://example.com", "venue": ours}, page)
            self.assertEqual(found.venue, shown)

    def test_jsonld_and_its_category_text(self):
        page = ('<script type="application/ld+json">{"@type": "Event", "name": "Hamlet", "startDate": "2027-01-20T20:00:00-05:00",'
                f'"description": "{ABOUT}"}}</script>')
        (event,) = formats.parse_jsonld("club", {"venue": "The Club", "url": "https://a.test"}, page)
        self.assertEqual((event.about, event.text), (ABOUT, ABOUT))


class TicketmasterTest(unittest.TestCase):
    def test_ticketmaster_without_key_is_skipped(self):
        with patch.dict(os.environ, clear=True), self.assertRaises(helpers.Skip):
            formats.ticketmaster("t", {"venue_names": ["X"]}, WINDOW)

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
        with patch.dict(os.environ, TICKETMASTER_API_KEY="k"), patch.object(formats, "fetch_json", reply):
            found = formats.ticketmaster("t", settings, WINDOW)
        self.assertEqual([(e.title, e.timed) for e in found], [("Band", True), ("Later", False)])


class EventbriteTest(unittest.TestCase):
    def test_eventbrite_organizer_events(self):
        def item(i, name, venue, start="2027-01-15T01:00:00Z", end="2027-01-15T04:00:00Z", **extra):
            return {"id": i, "name": {"text": name}, "url": f"https://www.eventbrite.com/e/{i}?aff=x",
                    "start": {"utc": start}, "end": {"utc": end}, "summary": "Doors at 7",
                    "venue": {"name": venue, "address": {"address_1": "1 Main St", "city": "Cambridge",
                                                         "latitude": "42.36", "longitude": "-71.1"}}, **extra}
        pages = [
            {"events": [item("1", "Band Night", "Hall - A"), item("2", "Online thing", "Hall - A", online_event=True)],
             "pagination": {"has_more_items": True, "continuation": "abc"}},
            {"events": [item("3", "Other Room", "Hall - B")], "pagination": {"has_more_items": False}},
        ]
        asked = []
        def fake(url, headers=None):
            asked.append((url, headers))
            return pages[len(asked) - 1]
        with patch.dict(os.environ, {"EVENTBRITE_API_KEY": "k"}), patch.object(formats, "fetch_json", fake):
            found = formats.eventbrite("eb", {"organizer_id": "9", "venue_names": ["Hall - A"],
                                              "rename": {"Hall - A": "Hall A"}}, WINDOW)
        [e] = found
        self.assertEqual((e.title, e.venue, e.url, e.geo, e.details, e.start.hour),
                         ("Band Night", "Hall A, 1 Main St, Cambridge", "https://www.eventbrite.com/e/1",
                          (42.36, -71.1), "Doors at 7", 1))
        self.assertEqual(asked[0][1], {"Authorization": "Bearer k"})  # key in a header, not the URL
        self.assertIn("continuation=abc", asked[1][0])
        with patch.dict(os.environ, {"EVENTBRITE_API_KEY": ""}):
            self.assertRaises(helpers.Skip, formats.eventbrite, "eb", {"organizer_id": "9"}, WINDOW)

    def test_eventbrite_cities(self):
        def item(i, city):
            return {"id": i, "name": {"text": "Party"}, "url": "https://e.test/1?x=1", "is_free": True,
                    "start": {"utc": "2027-01-20T01:00:00Z"}, "end": {"utc": "2027-01-20T03:00:00Z"},
                    "venue": {"name": "Taproom", "address": {"address_1": "1 Main St", "city": city}}}
        data = {"events": [item("1", "Boston"), item("2", "Waltham")], "pagination": {}}
        with patch.dict("os.environ", {"EVENTBRITE_API_KEY": "k"}), patch.object(formats, "fetch_json", return_value=data):
            self.assertEqual([e.uid for e in formats.eventbrite("e", {"organizer_id": "9", "cities": ["Boston"]}, WINDOW)], ["1"])
            full = {"organizer_id": "9", "cities": ["Boston"], "rename": {"Taproom": "The Tap, 1 Main Street, Boston, MA"}}
            self.assertEqual(formats.eventbrite("e", full, WINDOW)[0].venue, "The Tap, 1 Main Street, Boston, MA")
            short = {"organizer_id": "9", "cities": ["Boston"], "rename": {"Taproom": "The Tap"}}
            self.assertEqual(formats.eventbrite("e", short, WINDOW)[0].venue, "The Tap, 1 Main St, Boston")


class WebsiteSystemsTest(unittest.TestCase):
    def test_squarespace_event_list(self):
        page = (
            '<div class="eventlist">'
            '<article class="eventlist-event eventlist-event--upcoming">'
            '<h1 class="eventlist-title"><a href="/home/2027/1/15/fools" class="eventlist-title-link">Fools &amp; Co</a></h1>'
            '<time class="event-date" datetime="2027-01-15">Friday</time>'
            '<time class="event-time-12hr-start" datetime="2027-01-15">7:00\u202fPM</time>'
            '<time class="event-time-12hr-end" datetime="2027-01-15">8:30\u202fPM</time>'
            '<time class="event-time-24hr-start" datetime="2027-01-15">19:00</time>'
            '<div class="eventlist-excerpt"><p>$5 / all ages</p></div></article>'
            '<article class="eventlist-event eventlist-event--past">'
            '<h1 class="eventlist-title"><a href="/home/old">Old</a></h1></article></div>'
        )
        with patch_fetch(formats, lambda url: page):
            found = formats.squarespace_events("lily", {"url": "https://lily.example/events", "venue": "Lily"}, WINDOW)
        [e] = found
        self.assertEqual((e.title, e.start.hour, e.end.hour, e.end.minute, e.url, e.details),
                         ("Fools & Co", 19, 20, 30, "https://lily.example/home/2027/1/15/fools", "$5 / all ages"))

    def test_ticketweb_rooms_years_and_duplicates(self):
        def show(title, when, room, number):
            return (
                '<div class="tw-section"><div class="tw-image"><a href="x" title="Event Image Link- '
                f'{title} | {when}"></a></div><div class="tw-prefix">The Middle East presents:</div>'
                f'<div class="tw-name"><a href="https://www.ticketweb.com/event/x/{number}?pl=me" '
                f'title="Event Name - {title} | {when}">{title}</a></div>'
                f'<span class="tw-venue-name">@ {room}</span><div class="tw-age-restriction">18+</div></div>'
            )
        home = "tw-plugin-upcoming-event-list" + show("Band", "12 February 8:00 PM", "Middle East - Upstairs", 1)
        room = "tw-plugin-upcoming-event-list" + show("Band", "12 February 8:00 PM", "Middle East - Upstairs", 1) \
            + show("Early", "5 January 7:00 PM", "Sonia", 2)
        settings = {"pages": ["a", "b"], "venue": "ME", "rooms": {"Middle East - Upstairs": "Upstairs"}}
        with patch.object(formats, "fetch_all", lambda urls: [home, room]):
            found = formats.ticketweb_wordpress("me", settings, Window(NOW, 400))
        self.assertEqual(
            sorted((e.title, e.start.year, e.start.month, e.start.hour, e.venue, e.details) for e in found),
            [("Band", 2027, 2, 20, "Upstairs", "18+"), ("Early", 2028, 1, 19, "ME", "18+")],
        )  # Jan 5 is before "today" (Jan 10, 2027), so it means next year

    def test_tribe_pages_skips_and_prices(self):
        def event(i, title, cost="", kinds=()):
            return {"id": i, "title": title, "start_date": "2027-01-15 20:00:00", "end_date": "2027-01-15 22:30:00",
                    "all_day": False, "url": f"https://x.test/{i}", "cost": cost, "description": "<p>Hi</p>",
                    "categories": [{"name": k} for k in kinds]}
        pages = [{"total_pages": 2, "events": [event(1, "Rock &#038; Roll", "$12 &#8211; $20", ["Standup Comedy"])]},
                 {"total_pages": 2, "events": [event(2, "No Event Tonight-Check Our Calendar"), event(3, "Free one", "Free")]}]
        settings = {"site": "https://x.test", "venue": "X, 1 Main St", "skip": ["^no event tonight"],
                    "types": {"Standup Comedy": "comedy"}}
        with patch.object(formats, "fetch_json", side_effect=pages):
            first, second = formats.tribe("x", settings, WINDOW)
        self.assertEqual((first.title, first.price, first.category, first.start.hour), ("Rock & Roll", 12.0, "comedy", 20))
        self.assertEqual((second.title, second.price), ("Free one", 0.0))


class WeeklyTest(unittest.TestCase):
    def test_weekly_on_several_days(self):
        found = formats.weekly("pub", {"title": "Session", "days": {"monday": "20:00", "saturday": "16:00"},
                                       "venue": "Pub", "url": "https://pub.example"}, Window(NOW, 13))
        self.assertEqual(sorted((e.start.strftime("%a"), e.start.hour) for e in found),
                         [("Mon", 20), ("Mon", 20), ("Sat", 16), ("Sat", 16)])

    def test_weekly_season_and_skips(self):
        settings = {"title": "Market", "weekday": "saturday", "time": "09:30", "venue": "Armory", "url": "u",
                    "from": "2027-01-16", "until": "2027-02-06", "skip_dates": ["2027-01-23"], "price": 0}
        found = formats.weekly("m", settings, WINDOW)
        self.assertEqual([e.day for e in found], [date(2027, 1, 16), date(2027, 1, 30), date(2027, 2, 6)])
        self.assertEqual(found[0].price, 0)

    def test_first_thursday_of_the_month(self):
        settings = {"title": "Quiz", "weekday": "thursday", "time": "19:00", "venue": "Pub", "url": "u", "week_of_month": 1}
        self.assertEqual([e.day for e in formats.weekly("q", settings, WINDOW)], [date(2027, 2, 4), date(2027, 3, 4), date(2027, 4, 1)])
