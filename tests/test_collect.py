import os
import re
import unittest
from datetime import datetime, timezone
from pathlib import Path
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

    def test_joining_in(self):
        for title in ("Drag Bingo", "Emo Night Karaoke", "Board Game Night", "Wednesday Tile Club: Mahjong", "Singles Mixer"):
            self.check("games", title)
        for title in ("Collage Night", "Boston Queer Fiber Arts Night", "Drink and Draw Monthly Meet-Up", "Holiday Craft Night", "Knitting Circle", "Harbor Run Club"):
            self.check("community", title)
        self.check("theater", "2027 Drag Nights")
        self.check("trivia", "Drag Trivia")
        self.check("music", "Open Mic & Karaoke Wednesdays")
        self.check("community", "Astronomy on Tap")

    def test_groups(self):
        from social_calendar.collect import category_list
        self.assertEqual([c["group"] for c in category_list(self.config).values()], ["Play"] * 2 + ["Listen"] * 2 + ["Watch"] * 3 + ["Explore"] * 2)

    def test_category_colors(self):
        from social_calendar.collect import category_list
        found = category_list({"category_groups": {"Listen": "#111111"}, "categories": {
            "comedy": {"name": "Comedy", "group": "Listen", "color": "#222222"},
            "music": {"name": "Live Music", "group": "Listen"},
            "stray": {"name": "Stray"}}})
        self.assertEqual({k: (c["color"], c["group_color"]) for k, c in found.items()}, {
            "comedy": ("#222222", "#111111"), "music": ("#111111", "#111111"), "stray": ("#8a8f98", "#8a8f98")})

    def test_every_color_is_its_own_and_readable(self):
        from social_calendar.collect import category_list
        rgb = lambda c: [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        light = lambda c: sum(w * (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4) for w, x in zip((0.2126, 0.7152, 0.0722), c))
        contrast = lambda a, b: (max(light(a), light(b)) + 0.05) / (min(light(a), light(b)) + 0.05)
        css = (Path(__file__).parent.parent / "site" / "style.css").read_text()
        themes = []
        for start in (":root {", ':root[data-theme="dark"] {'):
            block = css.split(start, 1)[1].split("}", 1)[0]
            themes.append({n: rgb(re.search(rf"--{n}: (#[0-9a-f]{{6}});", block)[1]) for n in ("bg", "card", "chip", "ink")})
        colors = {k: c["color"] for k, c in category_list(self.config).items()}
        self.assertEqual(len(set(colors.values())), len(colors))
        for key, color in colors.items():
            self.assertRegex(color, r"^#[0-9a-f]{6}$", key)
            self.assertIn("color", self.config["categories"][key])
            for theme in themes:
                # Words are three quarters the category's color and a quarter the text's (style.css).
                words = [0.75 * a + 0.25 * b for a, b in zip(rgb(color), theme["ink"])]
                for behind in ("bg", "card", "chip"):
                    self.assertGreaterEqual(contrast(words, theme[behind]), 4.5, f"{key} words on {behind}")
                for behind in ("bg", "card"):
                    self.assertGreaterEqual(contrast(rgb(color), theme[behind]), 3, f"{key} bar on {behind}")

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

    def test_closed_notices_are_left_out(self):
        notices = ["club closed", "Closed", "CLOSED!", "Closed Dec 24 & 25 & 26", "12/27 Closed at 8pm", "Closed for Shopping",
                   "Library Closed", "Lilypad is closed for a private event.", "We're Closed", "Dec 25: Closed", "Closed Christmas Day", "Closed New Year's Eve"]
        shows = ["Case Closed", "Behind Closed Doors", "Closed Circuit", "The Closed Set with DJ Ray", "Closing Night Party",
                 "Disclosed", "Enclosed for You"]
        self.check_left_out(notices, shows)

    def test_other_notices_are_left_out(self):
        notices = ["Closing early", "12/24 Closing at 8pm", "We're closing early tonight", "Taproom closes at 6 p.m.", "Early Closing - Dec 31",
                   "No show tonight", "NO EVENT TONIGHT!", "No Live Music Today", "Holiday Hours", "Modified Hours 12/24 & 12/25",
                   "** Private Event **", "Private Function", "Venue Buyout", "Private Rental (Sat Jan 9)", "Placeholder"]
        shows = ["Closing Night", "Closing Reception", "Closer", "Close-Up", "The Private Life of Sherlock Holmes", "Private Party", "Private Lives",
                 "@ — SOLD OUT!", "SOLD OUT! Eli Rallo: I Hope Eden Reads This", "Side Quest Cozy Hours", "Holiday Hours: A Cabaret",
                 "No Show", "No Music Tonight, Just Comedy", "Who's On Tonight?", "The Buyout", "TBA", "Secret Headliner and Friends",
                 "Hold Onto Your Butts", "Off Book - The Improvised Musical", "Absolutely (Moved from Brighton Music Hall)", "The Early Closers"]
        self.check_left_out(notices, shows, exclude=["private event"])

    def check_left_out(self, notices, shows, **source):
        later = datetime(2027, 1, 12, 20, tzinfo=timezone.utc)
        listed = [Event("s", t, t, later, "v", "https://example.com") for t in notices + shows]
        found = self.run_with(listed, **source).events
        self.assertEqual(sorted(e.title for e in found), sorted(shows))

    def test_address_is_not_repeated(self):
        page = """<script type="application/ld+json">{"@type": "Event", "name": "Show", "startDate": "2027-02-01T20:00:00-05:00",
            "location": {"address": "5 Main St, Cambridge, MA"}}</script>"""
        for ours, shown in (("Club, 5 Main St, Cambridge, MA",) * 2, ("Club", "Club, 5 Main St, Cambridge, MA")):
            [found] = sources.parse_jsonld("s", {"url": "https://example.com", "venue": ours}, page)
            self.assertEqual(found.venue, shown)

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


class SmallClubTest(unittest.TestCase):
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
        with patch.object(sources, "fetch", lambda url: page):
            found = sources.squarespace_events("lily", {"url": "https://lily.example/events", "venue": "Lily"}, WINDOW)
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
        with patch.object(sources, "fetch_all", lambda urls: [home, room]):
            found = sources.ticketweb_wordpress("me", settings, Window(NOW, 400))
        self.assertEqual(
            sorted((e.title, e.start.year, e.start.month, e.start.hour, e.venue, e.details) for e in found),
            [("Band", 2027, 2, 20, "Upstairs", "18+"), ("Early", 2028, 1, 19, "ME", "18+")],
        )  # Jan 5 is before "today" (Jan 10, 2027), so it means next year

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
        with patch.object(sources, "fetch_json", lambda url: asked.append(url) or reply):
            found = sources.tunehatch("cantab", {"venue_ids": ["v1"], "address": "738 Mass Ave"}, WINDOW)
        [e] = found
        self.assertEqual((e.title, e.start.hour, e.end.hour, e.url, e.geo, e.details),
                         ("Dancehall", 22, 2, "https://tunehatch.com/shows/dancehall", (42.36, -71.1), "21+"))
        self.assertIn("private=false", asked[0])

    def test_huntington_productions_as_runs(self):
        def card(slug, title, dates, where):
            return (f'<div class="c-event-card c-col"><a class="c-event-card__link" tabindex="0" role="button" '
                    f'href="https://h.example/whats-on/{slug}/"></a><h3 class="c-col-title">{title}</h3>'
                    f'<p class="c-event-card__date">{dates}</p><p class="c-event-card__venue">{where}</p></div>')
        page = (card("a", "Meet the Cartozians", "February 18 - March 21, 2027", "The Calderwood Pavilion, 527 Tremont St.")
                + card("b", "Hamlet", "March 4 - 7, 2027", "The Huntington Theatre, 264 Huntington Ave.")
                + card("a", "Meet the Cartozians", "February 18 - March 21, 2027", "The Calderwood Pavilion, 527 Tremont St.")
                + card("c", "Stream", "Digital Stream", "Online")
                + card("d", "Over", "November 24 – December 13, 2026", "The Huntington Theatre, 264 Huntington Ave."))
        found = sources.parse_huntington("h", page, Window(NOW, 400))
        self.assertEqual(
            [(e.title, e.start.isoformat(), e.end.isoformat(), e.venue) for e in found],
            [("Meet the Cartozians", "2027-02-18", "2027-03-21", "The Calderwood Pavilion, 527 Tremont St, Boston, MA"),
             ("Hamlet", "2027-03-04", "2027-03-07", "The Huntington Theatre, 264 Huntington Ave, Boston, MA")],
        )  # duplicates, streams and finished runs left out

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
        with patch.dict(os.environ, {"EVENTBRITE_API_KEY": "k"}), patch.object(sources, "fetch_json", fake):
            found = sources.eventbrite("eb", {"organizer_id": "9", "venue_names": ["Hall - A"],
                                              "rename": {"Hall - A": "Hall A"}}, WINDOW)
        [e] = found
        self.assertEqual((e.title, e.venue, e.url, e.geo, e.details, e.start.hour),
                         ("Band Night", "Hall A, 1 Main St, Cambridge", "https://www.eventbrite.com/e/1",
                          (42.36, -71.1), "Doors at 7", 1))
        self.assertEqual(asked[0][1], {"Authorization": "Bearer k"})  # key in a header, not the URL
        self.assertIn("continuation=abc", asked[1][0])
        with patch.dict(os.environ, {"EVENTBRITE_API_KEY": ""}):
            self.assertRaises(sources.Skip, sources.eventbrite, "eb", {"organizer_id": "9"}, WINDOW)

    def test_weekly_on_several_days(self):
        found = sources.weekly("pub", {"title": "Session", "days": {"monday": "20:00", "saturday": "16:00"},
                                       "venue": "Pub", "url": "https://pub.example"}, Window(NOW, 13))
        self.assertEqual(sorted((e.start.strftime("%a"), e.start.hour) for e in found),
                         [("Mon", 20), ("Mon", 20), ("Sat", 16), ("Sat", 16)])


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
