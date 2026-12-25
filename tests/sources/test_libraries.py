"""Library calendars."""
import json
import unittest
from datetime import datetime, timezone

from social_calendar import main
from social_calendar.collecting.collect import categorise
from social_calendar.model import TZ
from social_calendar.sources import libraries
from social_calendar.sources.helpers import Window
from tests.sources import patch_fetch

NOW = datetime(2027, 1, 10, 12, tzinfo=timezone.utc)
WINDOW = Window(NOW, 100)


class LibraryTest(unittest.TestCase):
    def test_cambridge(self):
        def item(n, title, campus="Main Library", audience="Adult", kind="Book Group", day="2027-01-14"):
            return (f"<item><title>{title}</title><link>https://x.example/event/{n}</link><category>{kind}</category>"
                    f"<libcal:eventid>{n}</libcal:eventid><libcal:date>{day}</libcal:date><libcal:start>19:00:00</libcal:start>"
                    f"<libcal:end>20:30:00</libcal:end><libcal:description>&#x3C;p&gt;Spooky&#x26;nbsp;reads&#x3C;/p&gt;</libcal:description>"
                    f"<libcal:campus>{campus}</libcal:campus><libcal:audience>{audience}</libcal:audience></item>")
        feed = "".join([
            item(1, "Horror Book Group (Main)"), item(2, "CANCELED Horror Book Group (Main)"), item(3, "Mindfulness", campus="Virtual"),
            item(4, "Sing-Along", audience="Young Children (ages 0-5)"), item(5, "English class", kind="ESOL"),
            item(6, "Brewery Book Club (Lamplighter)", campus=""), item(7, "Resume help"), item(8, "Long ago", day="2026-12-01"),
            item(9, "O&#039;Neill Book Group (O&#039;Neill/Virtual)", campus="O&#039;Neill Branch", audience="All Ages")])
        settings = main.load_config()["sources"]["cambridge-library"]
        with patch_fetch(libraries, return_value=f"<rss>{feed}</rss>"):
            found = libraries.libcal("cambridge-library", settings, WINDOW)
        self.assertEqual([(e.uid, e.title, e.venue.split(",")[0]) for e in found], [
            ("1", "Horror Book Group", "Cambridge Main Library"),
            ("6", "Brewery Book Club", "Lamplighter Broadway (Central Square)"),
            ("9", "O'Neill Book Group", "O'Neill Library")])
        self.assertEqual((found[0].start, found[0].end), (datetime(2027, 1, 14, 19, tzinfo=TZ), datetime(2027, 1, 14, 20, 30, tzinfo=TZ)))
        self.assertEqual(found[0].details, "Spooky reads")
        with patch_fetch(libraries, return_value=item(1, "Chess Hour", kind="Games and Recreation") + item(2, "Movie", kind="Film Screening")):
            chess, movie = libraries.libcal("cambridge-library", settings, WINDOW)
        config = main.load_config()
        self.assertEqual([categorise(e, settings, config) for e in (chess, movie)], ["community", "film"])

    def test_somerville(self):
        def block(slug, name, room="Auditorium", address="Central Library, 79 Highland Ave", text="", day="2027-01-23"):
            return '<script type="application/ld+json">' + json.dumps({
                "@type": "Event", "name": name, "startDate": day, "doorTime": "13:30:00", "duration": "PT9900S", "description": text,
                "url": f"https://x.example/calendar/{slug}/", "location": [{"name": room, "address": address}]}) + "</script>"
        page = "".join([
            block("games", "Board Games &#039;n&#039; Snacks"), block("story", "Storytime at West"), block("zoom", "Mystery Book Group", "Zoom", ""),
            block("kids", "Craft Hour", text="For ages 5-10."), block("mixed", "Craft Night", text="Ages 12-adult may register."),
            block("sale", "Book Sale", text="kids&#039; books are just $1"), block("off", "CANCELED - Chess Night"), block("closed", "Library Closed"),
            block("west", "Stitch Club", "Community Room", "West Branch , 40 College Ave"), block("past", "Old", day="2027-01-02")])
        asked = []
        with patch_fetch(libraries, side_effect=lambda url: asked.append(url) or page):
            found = libraries.assabet("somerville-library", main.load_config()["sources"]["somerville-library"], WINDOW)
        self.assertEqual([u.rsplit("/", 2)[1] for u in asked], ["2027-january", "2027-february"])
        self.assertEqual([e.uid for e in found], ["games", "mixed", "sale", "west"])
        self.assertEqual((found[0].title, found[0].end), ("Board Games 'n' Snacks", datetime(2027, 1, 23, 16, 15, tzinfo=TZ)))
        self.assertEqual(found[3].venue.split(",")[0], "Somerville West Branch Library")
