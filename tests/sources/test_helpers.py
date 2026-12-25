"""What the sources share: dates, titles, and runs of performances."""
import unittest
from datetime import date, datetime, timezone

from social_calendar import main
from social_calendar.sources import helpers
from social_calendar.sources.helpers import Window

NOW = datetime(2027, 1, 10, 12, tzinfo=timezone.utc)
LONG_WINDOW = Window(NOW, 200)


def times(events):
    return [e.start.strftime("%Y-%m-%d %H:%M") if e.timed else str(e.start) for e in events]


class DatesTest(unittest.TestCase):
    def test_weekly_dates_land_on_the_right_day(self):
        days = helpers.weekly_dates("Thursday", Window(NOW, 14))
        self.assertEqual([d.weekday() for d in days], [3, 3])


class TitlesTest(unittest.TestCase):
    def test_calm_title(self):
        for before, after in (("ANA PERA ’S GARDEN", "Ana Pera’s Garden"), ("JOY : A NIGHT AT THE FAIR", "Joy: A Night at the Fair"),
                              ("ZETA: The Drummers", "ZETA: The Drummers")):
            self.assertEqual(helpers.calm_title(before), after)

    def test_dates_and_venues_left_out_of_titles(self):
        config = main.load_config()["sources"]
        for source, title, tidy in [
            ("carrie-nation", "February 21st, 2027- Drag Me To Bunch @ Carrie Nation", "Drag Me To Bunch"),
            ("carrie-nation", "New Year's Eve Party at Carrie Nation", "New Year's Eve Party at Carrie Nation"),
            ("mad-monkfish", "Eli Block Quintet (Monkfish Concert Series)", "Eli Block Quintet"),
        ]:
            self.assertEqual(helpers.tidy_title(title, config[source]), tidy)


class RunTest(unittest.TestCase):
    def build(self, first, last, *stamps):
        return helpers.performances(first, last, [datetime.fromisoformat(s) for s in stamps], LONG_WINDOW,
                                    source="s", uid="show", title="Show", venue="V", url="u")

    def test_one_event_per_performance(self):
        found = self.build(date(2027, 2, 2), date(2027, 2, 3), "2027-02-03T19:00", "2027-02-02T19:00", "2027-02-03T14:00", "2027-02-03T14:00")
        self.assertEqual(times(found), ["2027-02-02 19:00", "2027-02-03 14:00", "2027-02-03 19:00"])
        self.assertEqual(len({e.key for e in found}), 3)
        self.assertEqual(found[0].uid, "show")  # the run's old id, so stars on it carry over

    def test_old_id_stays_with_opening_night(self):
        # Once open, a site may list only what's left: none of those is opening night.
        found = self.build(date(2027, 1, 5), date(2027, 1, 12), "2027-01-11T19:00", "2027-01-12T19:00")
        self.assertNotIn("show", [e.uid for e in found])

    def test_run_when_times_are_missing_or_disagree(self):
        for stamps in ([], ["2027-02-02T19:00"], ["2027-01-29T19:00", "2027-02-03T19:00"], ["2027-02-03T19:00"]):
            (run,) = self.build(date(2027, 2, 2), date(2027, 2, 3), *stamps)
            self.assertEqual((run.uid, run.start, run.end), ("show", date(2027, 2, 2), date(2027, 2, 3)))
