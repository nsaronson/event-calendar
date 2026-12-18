import copy
import unittest
from datetime import date, datetime, timedelta, timezone

from social_calendar.google import Conflict, Gone
from social_calendar.model import TZ, Event, SourceResult
from social_calendar.sync import sync

NOW = datetime(2027, 1, 10, 12, tzinfo=timezone.utc)
CONFIG = {
    "calendar_prefix": "Out: ",
    "categories": {"comedy": {"name": "Comedy"}, "music": {"name": "Live Music"}},
}


class FakeStore(dict):
    def read(self, name):
        return copy.deepcopy(self.get(name))

    def write(self, name, value, secret=False):
        self[name] = copy.deepcopy(value)


class FakeGoogle:
    def __init__(self):
        self.calendars, self.names = {}, {}

    def create_calendar(self, name):
        key = f"cal{len(self.names)}"
        self.calendars[key], self.names[key] = {}, name
        return key

    def rename_calendar(self, calendar, name):
        self.names[calendar] = name

    def events(self, calendar, time_min):
        if calendar not in self.calendars:
            raise Gone(calendar)
        return copy.deepcopy(list(self.calendars[calendar].values()))

    def insert(self, calendar, body):
        if body["id"] in self.calendars[calendar]:
            raise Conflict(body["id"])
        self.calendars[calendar][body["id"]] = body

    def update(self, calendar, body):
        self.calendars[calendar][body["id"]] = body

    def patch(self, calendar, event_id, body):
        new = body["extendedProperties"]["private"]
        self.calendars[calendar][event_id]["extendedProperties"]["private"].update(new)

    def delete(self, calendar, event_id):
        self.calendars[calendar][event_id]["status"] = "cancelled"

    def live(self, calendar):
        return [e for e in self.calendars[calendar].values() if e["status"] != "cancelled"]


def show(uid="1", category="comedy", start=None, title="Show"):
    start = start or (NOW + timedelta(days=5)).astimezone(TZ)
    return Event("club", uid, title, start, "Club", "https://example.com", category=category)


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.api, self.store = FakeGoogle(), FakeStore()

    def go(self, *events, config=CONFIG, now=NOW, **result):
        return sync(self.api, self.store, config, [SourceResult("club", list(events), **result)], now)

    def test_adds_once_and_only_creates_needed_calendars(self):
        self.assertEqual(self.go(show())["added"], 1)
        self.assertEqual(self.go(show())["unchanged"], 1)
        self.assertEqual(list(self.api.names.values()), ["Out: Comedy"])

    def test_updates_changed_event(self):
        self.go(show())
        self.assertEqual(self.go(show(title="New name"))["updated"], 1)

    def test_removes_then_restores_a_relisted_event(self):
        self.go(show("1"), show("2"))
        self.assertEqual(self.go(show("1"))["removed"], 1)
        self.assertEqual(self.go(show("1"), show("2"))["added"], 1)
        self.assertEqual(len(self.api.live("cal0")), 2)

    def test_event_deleted_by_hand_stays_deleted(self):
        self.go(show())
        self.api.delete("cal0", show().google_id)
        self.assertEqual(self.go(show())["left deleted"], 1)
        self.assertEqual(self.api.live("cal0"), [])

    def test_failed_or_skipped_source_keeps_events(self):
        self.go(show())
        self.go(error="site down")
        self.go(skipped="no key")
        self.assertEqual(len(self.api.live("cal0")), 1)

    def test_past_and_in_progress_events_are_kept(self):
        self.go(show())
        self.go(now=NOW + timedelta(days=5, minutes=30))
        self.assertEqual(len(self.api.live("cal0")), 1)

    def test_manually_added_event_is_kept(self):
        self.go(show())
        self.api.calendars["cal0"]["mine"] = {
            "id": "mine", "status": "confirmed", "start": {"date": "2027-02-01"},
        }
        self.go(show())
        self.assertEqual(len(self.api.live("cal0")), 2)

    def test_changing_category_moves_the_event(self):
        self.go(show())
        self.go(show(category="music"))
        self.assertEqual((len(self.api.live("cal0")), len(self.api.live("cal1"))), (0, 1))

    def test_rename_and_remove_category(self):
        self.go(show())
        renamed = {"categories": {"comedy": {"name": "Standup"}}}
        self.go(show(), config=renamed)
        self.assertEqual(self.api.names["cal0"], "Standup")
        self.go(config={"categories": {"music": {"name": "Live Music"}}})
        self.assertEqual(self.api.live("cal0"), [])

    def test_deleted_calendar_is_recreated(self):
        self.go(show())
        del self.api.calendars["cal0"]
        self.assertEqual(self.go(show())["added"], 1)
        self.assertEqual(self.store["calendars"]["comedy"]["id"], "cal1")

    def test_unknown_time_becomes_all_day(self):
        self.go(show(start=date(2027, 4, 1)))
        event = self.api.live("cal0")[0]
        self.assertEqual((event["start"], event["end"]), ({"date": "2027-04-01"}, {"date": "2027-04-02"}))

    def test_multi_day_run_spans_its_dates(self):
        run = show(start=date(2027, 1, 5))
        run.end = date(2027, 1, 24)
        self.go(run)
        event = self.api.live("cal0")[0]
        self.assertEqual((event["start"], event["end"]), ({"date": "2027-01-05"}, {"date": "2027-01-25"}))
