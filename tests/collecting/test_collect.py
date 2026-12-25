"""Categories, what's left out, and shows listed twice."""
import re
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from social_calendar.collecting.collect import Deduper, categorise, load_config, merge_duplicates, run_source, turn
from social_calendar.model import Event, SourceResult, TZ
from social_calendar.sources.helpers import Window

NOW = datetime(2027, 1, 10, 12, tzinfo=timezone.utc)


def event(title, text=""):
    return Event("s", "1", title, NOW, "v", "https://example.com", text=text)


WINDOW = Window(NOW, 100)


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
        from social_calendar.collecting.collect import category_list
        self.assertEqual([c["group"] for c in category_list(self.config).values()], ["Play"] * 2 + ["Listen"] * 2 + ["Watch"] * 3 + ["Explore"] * 2)

    def test_category_colors(self):
        from social_calendar.collecting.collect import category_list
        found = category_list({"category_groups": {"Listen": "#111111"}, "categories": {
            "comedy": {"name": "Comedy", "group": "Listen", "color": "#222222"},
            "music": {"name": "Live Music", "group": "Listen"},
            "stray": {"name": "Stray"}}})
        self.assertEqual({k: (c["color"], c["group_color"]) for k, c in found.items()}, {
            "comedy": ("#222222", "#111111"), "music": ("#111111", "#111111"), "stray": ("#8a8f98", "#8a8f98")})

    def test_every_color_is_its_own_and_readable(self):
        from social_calendar.collecting.collect import category_list
        rgb = lambda c: [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        light = lambda c: sum(w * (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4) for w, x in zip((0.2126, 0.7152, 0.0722), c))
        contrast = lambda a, b: (max(light(a), light(b)) + 0.05) / (min(light(a), light(b)) + 0.05)
        css = (Path(__file__).parent.parent.parent / "site" / "style.css").read_text()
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

        with patch.dict("social_calendar.collecting.collect.SOURCE_TYPES", {"jsonld": fake}):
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

    def test_errors_are_contained(self):
        self.assertIn("boom", self.run_with(error=ValueError("boom")).error)


class UnknownTimeTest(unittest.TestCase):
    def test_hidden_until_announced_but_runs_kept(self):
        from datetime import date

        tbd = Event("s", "1", "Game", date(2027, 2, 1), "v", "https://e.com")
        run = Event("s", "2", "Musical", date(2027, 2, 1), "v", "https://e.com", end=date(2027, 2, 9))
        timed = Event("s", "3", "Show", datetime(2027, 2, 1, 20, tzinfo=timezone.utc), "v", "https://e.com")
        config = {"sources": {"s": {"type": "jsonld", "category": "c"}}, "categories": {"c": {"name": "C"}}}
        with patch.dict("social_calendar.collecting.collect.SOURCE_TYPES", {"jsonld": lambda *_: [tbd, run, timed]}):
            kept = run_source("s", config, WINDOW).events
        self.assertEqual({e.title for e in kept}, {"Musical", "Show"})

    def test_hiding_everything_is_not_a_failure(self):
        from datetime import date

        tbd = Event("s", "1", "Trivia", date(2027, 2, 1), "v", "https://e.com")
        config = {"sources": {"s": {"type": "jsonld", "category": "c"}}, "categories": {"c": {"name": "C"}}}
        with patch.dict("social_calendar.collecting.collect.SOURCE_TYPES", {"jsonld": lambda *_: [tbd]}):
            result = run_source("s", config, WINDOW)
        self.assertTrue(result.ok)
        self.assertEqual(result.events, [])


class DuplicateTest(unittest.TestCase):
    def test_venue_listing_beats_listing_site(self):
        when = datetime(2027, 1, 12, 19, 30, tzinfo=TZ)
        own = Event("pub-site", "1", "Tuesday Trivia", when, "The Pub, 2 Elm St", "u1")
        listing = Event("trivia", "2", "Trivia at The Pub", when, "The Pub, 2 Elm St, Cambridge", "u2",
                        details="Hosted by Ponder")
        other = Event("trivia", "3", "Trivia at Other Bar", when, "Other Bar", "u3")
        config = {"sources": {"trivia": {"type": "trivianearme"}, "pub-site": {"type": "weekly"}}}
        results = [SourceResult("trivia", [listing, other]), SourceResult("pub-site", [own])]
        self.assertEqual(merge_duplicates(results, config), 1)
        self.assertEqual([e.uid for e in results[0].events], ["3"])
        self.assertEqual(own.details, "Hosted by Ponder")

    def test_backup_loses_to_eventbrite_and_beats_listing_sites(self):
        config = {"sources": {"cal": {"type": "aeronaut", "backup": True}, "trivia": {"type": "trivianearme"}, "tickets": {"type": "eventbrite"}}}
        drag, quiz = datetime(2027, 2, 10, 20, tzinfo=TZ), datetime(2027, 2, 9, 20, tzinfo=TZ)
        place = "Aeronaut Brewing Company, 14 Tyler St"

        def results():
            return [
                SourceResult("trivia", [Event("trivia", "1", "Trivia at Aeronaut Brewing Company", quiz, place, "https://t.test")]),
                SourceResult("cal", [Event("cal", "2", "Indie Trivia at Aeronaut", quiz, place, "https://a.test"),
                                     Event("cal", "3", "Glitter Valentine", drag, place, "https://www.eventbrite.com/e/5"),
                                     Event("cal", "4", "Drink and Draw", drag, place, "https://a.test")]),
                SourceResult("tickets", [Event("tickets", "5", "2027 Drag Nights", drag, "Aeronaut Brewing Co.", "https://www.eventbrite.com/e/6")]),
            ]

        whole, streamed, dedupe = results(), results(), Deduper()
        merge_duplicates(whole, config)
        for result in sorted(streamed, key=lambda r: turn(r, config)):  # as the sync does
            dedupe.add(result)
        for done in (whole, streamed):
            self.assertEqual([[e.uid for e in r.events] for r in done], [[], ["2", "4"], ["5"]])

    def test_neighbors_with_different_names_are_different_places(self):
        when = datetime(2027, 1, 12, 19, tzinfo=TZ)

        def open_mics():
            return [SourceResult("passim", [Event("passim", "1", "Open Mic", when, "Club Passim, 47 Palmer St, Cambridge, MA", "u", geo=(42.37428, -71.12005))]),
                    SourceResult("comedy", [Event("comedy", "2", "Free Comedy Open-Mic", when, "The Comedy Studio, 5 John F. Kennedy St, Cambridge, MA", "u", geo=(42.37334, -71.11964))])]

        self.assertEqual(merge_duplicates(open_mics(), {"sources": {}}), 0)
        for order in (1, -1):  # sources finish in any order
            dedupe = Deduper()
            self.assertEqual([dedupe.add(r) for r in open_mics()[::order]], [0, 0])

    def test_one_place_under_two_names(self):
        day, spot = datetime(2027, 1, 9, 9, 30, tzinfo=TZ), (42.39100, -71.10500)
        for here, there in (("Arts at the Armory, 191 Highland Ave", spot), ("191 Highland Avenue", spot)), \
                           (("Remnant Brewing, 2 Bow Market Way", spot), ("Remnant Brewing Satellite", (42.39190, -71.10500))):
            rows = [SourceResult(str(i), [Event(str(i), "1", "Winter Farmers Market", day, venue, "u", geo=geo)])
                    for i, (venue, geo) in enumerate((here, there))]
            self.assertEqual(merge_duplicates(rows, {"sources": {}}), 1)

    def test_different_shows_same_time_kept(self):
        when = datetime(2027, 1, 12, 20, tzinfo=TZ)
        a = Event("a", "1", "Leah Rudick", when, "Laugh Boston", "u")
        b = Event("b", "2", "Dirty Disney", when, "Laugh Boston", "u")
        results = [SourceResult("a", [a]), SourceResult("b", [b])]
        self.assertEqual(merge_duplicates(results, {"sources": {}}), 0)

    def test_tommy_is_listed_once(self):
        when = datetime(2027, 5, 4, 19, tzinfo=TZ)
        def result(source, venue):
            return SourceResult(source, events=[Event(source, "1", "The Who’s Tommy" if source[0] == "b" else "The Who's Tommy", when, venue, "u")])
        results = [result("emerson-colonial", "Emerson Colonial Theatre, 106 Boylston St, Boston, MA"), result("broadway-in-boston", "Emerson Colonial Theatre")]
        config = {"sources": {"broadway-in-boston": {}, "emerson-colonial": {"backup": True}}}
        self.assertEqual(merge_duplicates(results, config), 1)
        self.assertEqual([len(r.events) for r in results], [0, 1])
