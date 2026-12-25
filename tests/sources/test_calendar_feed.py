"""Calendar feeds (.ics): time zones, all-day events and repeats."""
import unittest
from datetime import date, datetime, timedelta, timezone

from social_calendar.model import TZ
from social_calendar.sources.calendar_feed import parse_ical, places
from social_calendar.sources.helpers import Window

NOW = datetime.now(timezone.utc)
SOON = (NOW + timedelta(days=3)).astimezone(TZ).replace(hour=20, minute=0, second=0, microsecond=0)
SITE = "https://club.example"


def ics(*events):
    return "BEGIN:VCALENDAR\r\nX-WR-CALNAME:Club Nights\r\n" + "".join(
        "BEGIN:VEVENT\r\n" + e.strip().replace("\n", "\r\n") + "\r\nEND:VEVENT\r\n" for e in events) + "END:VCALENDAR\r\n"


def one(n, when=SOON, **more):
    return f"UID:{n}\nSUMMARY:Night {n}\nDTSTART;TZID=America/New_York:{when:%Y%m%dT%H%M%S}" + "".join(f"\n{k}:{v}" for k, v in more.items())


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
