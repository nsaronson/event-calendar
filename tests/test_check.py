"""The "Add a source" check: calendar systems, feeds, links followed, reasons."""
import json
import os
import tempfile
import time
import unittest
import urllib.error
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from social_calendar import added, api, http, main
from social_calendar.collect import load_config, run_source
from social_calendar.events import LocalStore
from social_calendar.flags import LocalFlags
from social_calendar.ical import parse_ical, places
from social_calendar.model import TZ
from social_calendar.sources import Window

NOW = datetime.now(timezone.utc)
SOON = (NOW + timedelta(days=3)).astimezone(TZ).replace(hour=20, minute=0, second=0, microsecond=0)
SITE = "https://club.example"
TRIBE_PAGE = ('<title>The Club</title><link rel="https://api.w.org/" href="https://club.example/wp-json/">'
              '<div class="tribe-events">')


def tribe_json(*starts, total=None):
    return json.dumps({"total": total or len(starts), "total_pages": 1, "events": [
        {"id": n, "title": f"Band {n}", "start_date": f"{s:%Y-%m-%d %H:%M:%S}", "end_date": f"{s + timedelta(hours=2):%Y-%m-%d %H:%M:%S}",
         "url": f"{SITE}/event/{n}", "venue": {"venue": "The Club"}} for n, s in enumerate(starts)]})


def ics(*events):
    return "BEGIN:VCALENDAR\r\nX-WR-CALNAME:Club Nights\r\n" + "".join(
        "BEGIN:VEVENT\r\n" + e.strip().replace("\n", "\r\n") + "\r\nEND:VEVENT\r\n" for e in events) + "END:VCALENDAR\r\n"


def one(n, when=SOON, **more):
    return f"UID:{n}\nSUMMARY:Night {n}\nDTSTART;TZID=America/New_York:{when:%Y%m%dT%H%M%S}" + "".join(f"\n{k}:{v}" for k, v in more.items())


class Web:
    """Stands in for the internet; keys are addresses, matched without the query if need be."""
    def __init__(self, pages):
        self.pages, self.asked = pages, []

    def __call__(self, url, limit=0, deadline=None, may_read=None, **_):
        self.asked.append(url)
        found = self.pages.get(url, self.pages.get(url.split("?")[0]))
        if isinstance(found, Exception):
            raise found
        if found is None:
            raise urllib.error.HTTPError(url, 404, "nope", {}, None)
        return url, found


def check(pages, url=SITE + "/events"):
    web = Web(pages)
    with patch.object(added, "safe_fetch", web), patch.object(added, "MIN_GAP", 0):
        return added.check(url, NOW), web


class FormatsTest(unittest.TestCase):
    def test_wordpress_events_calendar(self):
        found, _ = check({SITE + "/events": TRIBE_PAGE, SITE + "/wp-json/tribe/events/v1/events": tribe_json(SOON, total=31)})
        self.assertEqual((found["ok"], found["type"], found["site"], found["count"]), (True, "tribe", SITE, 31))
        self.assertEqual(found["sample"][0], {"title": "Band 0", "start": SOON.isoformat()})

    def test_wordpress_address_on_another_site_is_not_trusted(self):
        page = TRIBE_PAGE.replace("https://club.example/wp-json/", "https://evil.example/wp-json/")
        self.assertEqual(added.tribe_site(page, SITE + "/events"), SITE)

    def test_linked_calendar_feed(self):
        found, _ = check({SITE + "/events": '<title>Club</title><a href="webcal://club.example/all.ics">Subscribe</a>',
                          SITE + "/all.ics": ics(one(1), one(2))})
        self.assertEqual((found["type"], found["feed"], found["url"], found["count"]),
                         ("ical", SITE + "/all.ics", SITE + "/events", 2))

    def test_pasted_calendar_feed(self):
        found, _ = check({SITE + "/all.ics": ics(one(1))}, "webcal://club.example/all.ics")
        self.assertEqual((found["ok"], found["type"], found["name"]), (True, "ical", "Club Nights"))

    def test_add_to_calendar_links_are_not_a_feed(self):
        self.assertFalse(check({SITE + "/events": '<a href="/one.ics">Add</a>', SITE + "/one.ics": ics(one(1))})[0]["ok"])
        many = "".join(f'<a href="/{n}.ics">Add</a>' for n in range(9))
        self.assertEqual(added.feed_links(many, SITE), [])

    def test_several_places_are_pointed_out(self):
        found, _ = check({SITE + "/a.ics": ics(one(1, LOCATION="The Club\\, 1 Main St"), one(2, LOCATION="The Park"))}, SITE + "/a.ics")
        self.assertIn("2 or more different places", found["warning"])


class FollowingTest(unittest.TestCase):
    def test_home_page_leads_to_events_page(self):
        home = '<a href="/about">About</a><a href="https://other.example/events">Events</a><a href="/events">Events</a>'
        found, web = check({SITE + "/": home, SITE + "/events": TRIBE_PAGE,
                            SITE + "/wp-json/tribe/events/v1/events": tribe_json(SOON)}, SITE + "/")
        self.assertEqual((found["ok"], found["url"], found["via"]), (True, SITE + "/events", "on its events page"))
        self.assertFalse([u for u in web.asked if "other.example" in u])

    def test_other_pages_are_not_followed(self):
        _, web = check({SITE + "/about": '<a href="/events">Events</a>', SITE + "/events": ""}, SITE + "/about")
        self.assertNotIn(SITE + "/events", web.asked)

    def test_at_most_two_links_and_eight_pages(self):
        home = "".join(f'<a href="/{p}">x</a>' for p in ("events", "calendar", "shows", "schedule"))
        self.assertEqual(len(added.event_links(home, SITE + "/")), 2)
        visit = added.Visit(pages=1)
        with patch.object(added, "safe_fetch", Web({SITE + "/a": "", SITE + "/b": ""})):
            visit.get(SITE + "/a")
            with self.assertRaises(added.OutOfTime):
                visit.get(SITE + "/b")


class ReasonsTest(unittest.TestCase):
    def reason(self, pages, url=SITE + "/events"):
        found = check(pages, url)[0]
        self.assertFalse(found["ok"])
        return found["reason"]

    def test_each_reason(self):
        api_url = SITE + "/wp-json/tribe/events/v1/events"
        past = json.dumps({"@type": "Event", "name": "Old", "startDate": "2020-01-01T20:00:00-05:00"})
        day = json.dumps({"@type": "Event", "name": "Fair", "startDate": f"{SOON:%Y-%m-%d}"})
        cases = {
            "nothing upcoming": {SITE + "/events": TRIBE_PAGE, api_url: tribe_json()},
            "nothing upcoming ": {SITE + "/events": f'<script type="application/ld+json">{past}</script>'},
            "what time they start": {SITE + "/events": f'<script type="application/ld+json">{day}</script>'},
            "(504)": {SITE + "/events": TRIBE_PAGE, api_url: urllib.error.HTTPError(api_url, 504, "", {}, None)},
            "refuses automated requests for this page (error 403)": {SITE + "/events": urllib.error.HTTPError(SITE, 403, "", {}, None)},
            "this page wasn't found": {},
            "took too long": {SITE + "/events": TimeoutError("timed out")},
            "an Elfsight widget": {SITE + "/events": '<script src="https://static.elfsight.com/platform.js"></script>'},
            "an embedded Google Calendar": {SITE + "/events": '<iframe src="https://calendar.google.com/calendar/embed?src=a"></iframe>'},
            "runs its own code": {SITE + "/events": '<body><div id="root"></div><script src="/app.js"></script></body>'},
            "save it as a reminder": {SITE + "/events": "<p>Come and see us</p>"},
            "robots.txt asks automated tools not to read its event list": {
                SITE + "/robots.txt": "User-agent: *\nDisallow: /wp-json", SITE + "/events": TRIBE_PAGE, api_url: tribe_json(SOON)},
            "robots.txt asks automated tools not to read its calendar feed": {
                SITE + "/robots.txt": "User-agent: *\nDisallow: /x.ics", SITE + "/events": '<a href="webcal://club.example/x.ics">', SITE + "/x.ics": ics(one(1), one(2))},
        }
        cases[list(cases)[-1]][SITE + "/events"] += "Subscribe</a>"
        for expected, pages in cases.items():
            with self.subTest(expected):
                self.assertIn(expected.strip(), self.reason(pages))

    def test_slow_sites_end_on_time(self):
        pages = {SITE + "/robots.txt": "User-agent: *\nCrawl-delay: 10", SITE + "/events": TRIBE_PAGE}
        began = time.monotonic()
        with patch.object(added, "safe_fetch", Web(pages)):
            found = added.check(SITE + "/events", NOW, seconds=3)
        self.assertLess(time.monotonic() - began, 3)
        self.assertIn("too long", found["reason"])


class SafetyTest(unittest.TestCase):
    def test_redirects_and_found_addresses_are_checked(self):
        blocked = []

        def no(url):
            blocked.append(url)
            raise added.Blocked(url)
        with patch.object(added, "check_address", lambda url: None), self.assertRaises(added.Blocked):
            added._CheckedRedirects(lambda url: no(url)).redirect_request(None, None, 302, "", {}, "https://x.example/")
        self.assertEqual(blocked, ["https://x.example/"])
        # A feed address inside the network is refused before any request.
        page = '<a href="http://169.254.169.254/latest/a.ics">x</a>'
        real = added.safe_fetch

        def fetch(url, *a, **k):
            return (url, page) if url == SITE + "/events" else real(url, *a, **k)
        with patch.object(added, "safe_fetch", fetch), patch.object(added, "MIN_GAP", 0), \
                patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("asked for it")):
            visit = added.Visit()
            visit.robots[SITE] = None, 0.0
            with patch.object(added, "Visit", lambda seconds: visit):
                self.assertFalse(added.check(SITE + "/events", NOW)["ok"])


class CalendarFeedTest(unittest.TestCase):
    window = Window(datetime(2030, 1, 1, 12, tzinfo=TZ), 60)

    def read(self, *events):
        return parse_ical("x", {"venue": "V", "url": SITE}, ics(*events), self.window)

    def starts(self, *events):
        return [f"{e.start:%m-%d %H:%M}" for e in self.read(*events)]

    def test_times_zones_and_text(self):
        got = self.read("UID:1\nSUMMARY:Rock\\, Pop &amp; more\nDESCRIPTION:Long\n  line\nDTSTART:20300105T010000Z\nDTEND:20300105T030000Z"
                        "\nBEGIN:VALARM\nDTSTART:19990101T000000\nEND:VALARM\nURL:javascript:alert(1)")[0]
        self.assertEqual((got.title, got.text, got.url), ("Rock, Pop & more", "Long line", SITE))
        self.assertEqual((got.start, got.end), (datetime(2030, 1, 4, 20, tzinfo=TZ), datetime(2030, 1, 4, 22, tzinfo=TZ)))

    def test_all_day_runs(self):
        got = self.read("UID:1\nSUMMARY:Fair\nDTSTART;VALUE=DATE:20300105\nDTEND;VALUE=DATE:20300108",
                        "UID:2\nSUMMARY:Day\nDTSTART;VALUE=DATE:20300105\nDTEND;VALUE=DATE:20300106")
        self.assertEqual([(e.start, e.end) for e in got], [(date(2030, 1, 5), date(2030, 1, 7)), (date(2030, 1, 5), None)])

    def test_weekly_with_skipped_moved_and_cancelled_dates(self):
        base = "UID:w\nSUMMARY:Jam\nDTSTART;TZID=America/New_York:20291204T193000\nRRULE:FREQ=WEEKLY;UNTIL=20300206T003000Z"
        got = self.starts(base + "\nEXDATE;TZID=America/New_York:20300108T193000",
                          "UID:w\nSUMMARY:Jam (late)\nRECURRENCE-ID;TZID=America/New_York:20300115T193000\nDTSTART;TZID=America/New_York:20300115T210000",
                          "UID:w\nSUMMARY:Jam\nSTATUS:CANCELLED\nRECURRENCE-ID;TZID=America/New_York:20300122T193000\nDTSTART;TZID=America/New_York:20300122T193000")
        self.assertEqual(sorted(got), ["01-01 19:30", "01-15 21:00", "01-29 19:30", "02-05 19:30"])

    def test_clock_time_kept_across_daylight_saving(self):
        self.window = Window(datetime(2030, 3, 1, 12, tzinfo=TZ), 20)
        self.assertEqual(self.starts("UID:1\nSUMMARY:A\nDTSTART;TZID=America/New_York:20300305T190000\nRRULE:FREQ=WEEKLY"),
                         ["03-05 19:00", "03-12 19:00", "03-19 19:00"])

    def test_other_rules(self):
        start = "UID:1\nSUMMARY:A\nDTSTART;TZID=America/New_York:20300101T190000\nRRULE:"
        cases = {"FREQ=MONTHLY;BYDAY=1TU": ["01-01", "02-05"], "FREQ=MONTHLY;BYDAY=-1FR": ["01-01", "01-25", "02-22"],
                 "FREQ=WEEKLY;INTERVAL=2;BYDAY=TU,TH;COUNT=4": ["01-01", "01-03", "01-15", "01-17"],
                 "FREQ=DAILY;COUNT=2": ["01-01", "01-02"], "FREQ=MONTHLY": ["01-01", "02-01", "03-01"],
                 "FREQ=MONTHLY;BYDAY=TU;BYSETPOS=2": ["01-01", "01-08", "02-12"],
                 "FREQ=HOURLY": ["01-01"], "FREQ=WEEKLY;BYDAY=XX": ["01-01"], "FREQ=DAILY;BYMONTH=1": ["01-01"]}
        for rule, days in cases.items():
            with self.subTest(rule):
                self.assertEqual([s[:5] for s in self.starts(start + rule)], days)

    def test_not_a_calendar_is_an_error(self):
        with self.assertRaises(ValueError):
            parse_ical("x", {"venue": "V", "url": SITE}, "<html>", self.window)
        self.assertEqual(places(ics(one(1, LOCATION="A\\, 1 St"), one(2, LOCATION="a"))), {"a"})


class AddingTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.flags = LocalFlags(Path(self.dir.name) / "f.json")
        self.events = LocalStore(Path(self.dir.name) / "e.json")
        nowhere = type("P", (), {"load": lambda s: {}, "save": lambda s, p: None})
        for p in (patch.dict(os.environ, {"DEV_USER": "me@example.com"}), patch.object(added, "MIN_GAP", 0),
                  patch.object(added, "check_address", lambda url: None), patch.object(api, "get_places", nowhere)):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("AWS_LAMBDA_FUNCTION_NAME", None)

    def post(self, path, body):
        result = api.route("POST", path, {}, json.dumps(body), events=self.events, flags=self.flags)
        return result["statusCode"], json.loads(result["body"])

    def test_added_kinds_are_collected_by_the_sync_too(self):
        cases = {"tribe": {SITE + "/events": TRIBE_PAGE, SITE + "/wp-json/tribe/events/v1/events": tribe_json(SOON)},
                 "ical": {SITE + "/events": '<a href="webcal://club.example/a.ics">x</a>', SITE + "/a.ics": ics(one(1), one(2))}}
        for kind, pages in cases.items():
            with self.subTest(kind), patch.object(added, "safe_fetch", Web(pages)), \
                    patch.object(http, "fetch", lambda url, **k: Web(pages)(url)[1]), \
                    patch("social_calendar.ical.fetch", lambda url, **k: Web(pages)(url)[1]):
                status, data = self.post("/api/sources", {
                    "url": SITE + "/events", "name": kind, "venue": "The Club, 1 Main St", "category": "music",
                    "type": "jsonld", "site": "https://evil.example", "feed": "https://evil.example/x.ics"})
                self.assertEqual((status, data["error"]), (200, ""))
                self.assertGreater(data["collected"], 0)
                config = load_config()
                settings = added.web_sources(self.flags, config)[f"web-{kind}"]
                self.assertEqual(settings["type"], kind)
                self.assertNotIn("evil", json.dumps(settings))  # what the browser sent is ignored
                result = run_source("s", {**config, "sources": {"s": settings}}, Window(NOW, 120))
                self.assertEqual(len(result.events), data["collected"])
                self.assertIn("already a source", self.post("/api/sources/check", {"url": SITE + "/events"})[1]["reason"])
                self.flags.put(added.SITE, f"source:web-{kind}", None)

    def test_slow_collection_is_left_to_the_daily_sync(self):
        pages = {SITE + "/events": TRIBE_PAGE, SITE + "/wp-json/tribe/events/v1/events": tribe_json(SOON)}
        with patch.object(added, "safe_fetch", Web(pages)), patch.object(api, "COLLECT_BY", 0.2), \
                patch.object(api, "run_source", lambda *a: time.sleep(1)):
            status, data = self.post("/api/sources", {"url": SITE + "/events", "name": "Slow", "venue": "V", "category": "music"})
        self.assertEqual((status, data["later"]), (200, True))
        self.assertIn("web-slow", added.web_sources(self.flags, load_config()))

    def test_built_in_wordpress_site_is_recognized_from_any_page(self):
        with patch.object(added, "safe_fetch", side_effect=AssertionError("no need to fetch")):
            found = self.post("/api/sources/check", {"url": "https://www.lizardloungeclub.com/events/"})[1]
        self.assertIn("already a source (lizard-lounge)", found["reason"])


class LiveRemindersTest(unittest.TestCase):
    def test_lists_without_saying_who_added_them(self):
        self.lines = []
        flags = type("F", (), {"for_user": lambda s, u: {"reminder:1": {"name": "Club", "note": "Later", "added_by": "me@example.com", "added_at": "2026-12-20"},
                                                       "health:x": {"error": ""}}})()
        with patch.object(main, "live_flags", lambda: flags), patch("builtins.print", lambda *a: self.lines.append(" ".join(a))):
            main.reminders(live=True)
        text = "\n".join(self.lines)
        self.assertIn("Club", text)
        self.assertNotIn("me@example.com", text)


if __name__ == "__main__":
    unittest.main()
