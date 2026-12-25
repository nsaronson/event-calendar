"""Free and cheap events."""
import unittest
from datetime import datetime, timezone

from social_calendar.collecting import prices
from social_calendar.model import Event

NOW = datetime(2027, 1, 10, 12, tzinfo=timezone.utc)


class DealTest(unittest.TestCase):
    def deal(self, title, details="", text="", price=None):
        return prices.deal(Event("s", "1", title, NOW, "v", "u", details=details, text=text, price=price))

    def test_wording(self):
        self.assertEqual(self.deal("Open Mic", details="Free admission"), "Free")
        self.assertEqual(self.deal("Folk Night (FREE)"), "Free")
        self.assertEqual(self.deal("Jazz", text="Pay what you can at the door"), "Pay what you can")
        self.assertEqual(self.deal("Sliding scale $5-20 benefit"), "Pay what you can")
        self.assertEqual(self.deal("DJ Night", details="No cover"), "No cover")

    def test_prices(self):
        self.assertEqual(self.deal("Show", price=0), "Free")
        self.assertEqual(self.deal("Show", price=10), "$10")
        self.assertEqual(self.deal("Show", price=15), "")
        self.assertEqual(self.deal("Show", details="$8 adv / $10 door"), "")  # text amounts aren't trusted
        self.assertEqual(self.deal("Trivia", details="Win a $10 gift card. $3 drafts"), "")
        self.assertEqual(self.deal("Trivia", details="Free @Sporcle trivia every Tuesday"), "Free")

    def test_not_free(self):
        self.assertEqual(self.deal("Gluten-free baking night", price=40), "")
        self.assertEqual(self.deal("Concert", text="Free parking behind the venue"), "")
        self.assertEqual(self.deal("Concert", text="free drink with your ticket", price=30), "")
