import unittest
from collections import Counter
from datetime import datetime
from unittest.mock import patch

from social_calendar import main
from social_calendar.collecting.sync_email import email, explain, summarize
from social_calendar.model import TZ, Event, SourceResult


def item(title, start, venue="The Club, 1 Main St"):
    return {"title": title, "start": start, "venue": venue, "all_day": False, "source": "club"}


def worked(name, n=1):
    event = Event(source=name, uid="1", url="https://club.example", title="Show", start=datetime(2030, 1, 1, 20, tzinfo=TZ), venue="The Club")
    return SourceResult(name, events=[event] * n)


def compose(*args, **kw):
    return email(summarize(*args, **kw))


class DigestTest(unittest.TestCase):
    def test_emailed_only_when_something_failed(self):
        sent = []
        sns = type("Sns", (), {"publish": lambda self, **kw: sent.append(kw)})()
        fake = type("Boto", (), {"client": staticmethod(lambda name: sns)})
        with patch.dict("os.environ", {"ALERT_TOPIC": "t"}), patch.dict("sys.modules", {"boto3": fake}), patch("builtins.print"):
            with patch.object(main, "run", lambda: ("Go Do Something: all good", "ALL GOOD", False)):
                main.handler({}, None)
            self.assertEqual(sent, [])
            with patch.object(main, "run", lambda: ("Go Do Something: Café needs a look", "NEEDS A LOOK (1)", True)):
                main.handler({}, None)
        self.assertEqual(sent, [{"TopicArn": "t", "Subject": "Go Do Something: Caf needs a look", "Message": "NEEDS A LOOK (1)"}])

    def test_failures_come_first_in_plain_words(self):
        results = [worked("goofs", 3), SourceResult("lizard-lounge", error="HTTPError: HTTP Error 504: Gateway Timeout"),
                   SourceResult("celtics", skipped="no Ticketmaster key yet")]
        known = {"lizard-lounge": {"last_ok": "2026-12-19T22:56:00+00:00"}}
        subject, text = compose(results, Counter(added=1, unchanged=2), [item("Band", "2026-12-21T20:00:00-05:00")],
                                Counter({"lizard-lounge": 20, "goofs": 3}), 23, known)
        self.assertEqual(subject, "Go Do Something: Lizard Lounge needs a look")
        self.assertTrue(text.startswith("NEEDS A LOOK (1)\n\nLizard Lounge\n  Its website took too long to answer (error 504)."))
        self.assertIn("Last worked Sat, Dec 19. Still showing 20 saved events.", text)
        self.assertIn("1 source updated normally. 23 upcoming events", text)
        self.assertIn("- Band, The Club, Mon, Dec 21", text)
        self.assertNotIn("Goofs", text)  # successes aren't listed one by one
        self.assertIn("Not set up (no Ticketmaster key yet): Celtics.", text)

    def test_all_good(self):
        subject, text = compose([worked("goofs"), SourceResult("red-sox")], Counter(unchanged=1), [], Counter(goofs=1), 1, {})
        self.assertEqual(subject, "Go Do Something: all good")
        self.assertTrue(text.startswith("ALL GOOD"))
        self.assertIn("no changes", text)
        self.assertIn("Nothing listed right now: Red Sox.", text)

    def test_long_lists_of_new_events_are_cut_and_dates_grouped(self):
        new = [item(f"Show {n}", f"2026-12-{n + 10}T20:00:00-05:00") for n in range(12)]
        new.append(item("Show 0", "2026-12-30T20:00:00-05:00"))
        _, text = compose([worked("club")], Counter(added=13), new, Counter(club=13), 13, {})
        self.assertIn("Show 0, The Club, Thu, Dec 10 (+1 more date)", text)
        self.assertIn("...and 4 more", text)

    def test_mail_problem_is_a_problem(self):
        subject, text = compose([worked("club")], Counter(), [], Counter(), 1, {}, mail_error="MessageRejected: no")
        self.assertEqual(subject, "Go Do Something: Emails about changed plans needs a look")
        self.assertTrue(text.startswith("NEEDS A LOOK (1)"))

    def test_unknown_errors_are_kept(self):
        self.assertEqual(explain("KeyError: 'events'"), "KeyError: 'events'.")


if __name__ == "__main__":
    unittest.main()
