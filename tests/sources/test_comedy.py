"""Goofs Comedy Club's reader."""
import unittest
from datetime import datetime, timezone

from social_calendar.sources import comedy
from social_calendar.sources.helpers import Window
from tests.sources import patch_fetch

NOW = datetime(2027, 1, 10, 12, tzinfo=timezone.utc)
WINDOW = Window(NOW, 100)


class GoofsTest(unittest.TestCase):
    def test_remembers_titles(self):
        sitemap = ("<loc>https://goofscomedy.com/p/show/2027-01-11-2000</loc>"
                   "<loc>https://goofscomedy.com/p/show/2027-02-20-2000</loc>")
        asked = []

        def fake_fetch(url, **kw):
            if url.endswith("sitemap.xml"):
                return sitemap
            asked.append(url)
            return f"<title>Show {url[-15:-5]} - Jan 11, 2027 | Goofs Comedy Club</title>"

        settings = {"_memory": {}}
        with patch_fetch(comedy, fake_fetch):
            first = comedy.goofs("goofs", settings, WINDOW)
            self.assertEqual(len(asked), 2)
            asked.clear()
            second = comedy.goofs("goofs", settings, WINDOW)
        self.assertEqual(asked, ["https://goofscomedy.com/p/show/2027-01-11-2000"])  # only the one coming up soon
        self.assertEqual([e.title for e in first], [e.title for e in second])

    def test_goofs_leaves_out_stock_text(self):
        def page(text):
            return r'self.__next_f.push([1,"{\"showType\":\"Late\",\"description\":\"%s\",\"promoPhoto\":null}"])' % text
        self.assertEqual(comedy.goofs_about(page(r"Two shows, \\\"early\\\" and late."), "A Night"), 'Two shows, "early" and late.')
        stock = "Our surprise headliner format brings you top-tier talent."
        self.assertEqual(comedy.goofs_about(page(stock), "Secret Headliner and Friends"), stock)
        self.assertEqual(comedy.goofs_about(page(stock), "Jane Doe and Friends"), "")
        self.assertEqual(comedy.goofs_about("<html>", "A Night"), "")
