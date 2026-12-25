import unittest
from datetime import date, datetime, timedelta
from unittest.mock import patch

from social_calendar.website import added_sources, posts
from social_calendar import api
from social_calendar.collecting.collect import load_config
from social_calendar.model import TZ
from tests import test_api

TODAY = date(2026, 12, 20)  # a Sunday
VENUES = ["The Den, 1 Oak St, Somerville, MA", "Jungle Room, 2 Elm St, Cambridge, MA"]


def read(text, spots=None):
    return posts.read_post(text, TODAY, VENUES, spots or {})


class ReadPostTest(unittest.TestCase):
    def check(self, text, **wanted):
        found = read(text)
        self.assertEqual(len(found), 1, found)
        self.assertEqual({k: found[0][k] for k in wanted}, wanted, text)

    def test_one_event(self):
        self.check("🎶 LIVE JAZZ NIGHT 🎶\nFriday, January 8th\n8pm - 11pm\n📍 Jungle Room\n$10 at the door\n#jazz", title="Live Jazz Night",
                   date="2027-01-08", time="20:00", end="23:00", venue=VENUES[1], price="10", check=[])
        self.check("We're hosting a vinyl swap on Sunday, Jan 10 from 12-4pm at Jungle Room! Free entry", title="Vinyl swap",
                   date="2027-01-10", time="12:00", end="16:00", price="0")
        self.check("𝗗𝗥𝗔𝗚 𝗕𝗜𝗡𝗚𝗢\nSat 1/9 | doors 7, show 8\ntix $15 adv / $20 door", title="Drag Bingo", date="2027-01-09", time="20:00", price="15")
        self.check("THE GREEN SISTERS\nFRI. JAN 15\nDOORS 7PM / SHOW 8PM\n$5 beers", title="The Green Sisters", time="20:00", price="")

    def test_times(self):
        for text, wanted in {"7-10pm": ("19:00", "22:00"), "11-2pm": ("11:00", "14:00"), "9pm-2am": ("21:00", "02:00"), "8pm til midnight": ("20:00", "00:00"),
                             "10-11am": ("10:00", "11:00"), "9-12am": ("21:00", "00:00"), "open until 9pm": ("", ""), "noon": ("12:00", ""), "7:30 p.m.": ("19:30", "")}.items():
            self.assertEqual(posts.times_in(text)[:2], wanted, text)

    def test_doubts_are_said(self):
        self.assertIn("The post says Saturday, but January 8 is a Friday.", read("Flea market\nSaturday Jan 8, 11am")[0]["check"])
        self.assertIn("That date has passed.", read("Party Dec 12 at 7pm")[0]["check"])
        self.assertIn("No date found.", read("New menu is here! Come try our burger.")[0]["check"])
        tonight = read("Tonight! Karaoke at 9pm. No cover")[0]
        self.assertEqual((tonight["title"], tonight["date"], tonight["time"]), ("Karaoke", "2026-12-20", "21:00"))
        self.assertIn("counted from December 20", tonight["check"][0])
        self.assertEqual(read("Tickets on sale Dec 21!\nBash, Thursday Dec 31, 9pm")[0]["date"], "2026-12-31")

    def test_lineups(self):
        rows = read("This week at Jungle Room:\nTue 1/5 - Karaoke 9pm\nWed 1/6 - Drag Bingo 8pm\nFri 1/8 - DJ Nomad 10pm")
        self.assertEqual([(r["title"], r["date"][5:], r["time"], r["venue"]) for r in rows],
                         [("Karaoke", "01-05", "21:00", VENUES[1]), ("Drag Bingo", "01-06", "20:00", VENUES[1]), ("DJ Nomad", "01-08", "22:00", VENUES[1])])
        blocks = read("JANUARY SHOWS\n\nJan 7\nThe Lumberjacks\n8pm, $12\n\nJan 14\nMoon Boots\n9pm, $15")
        self.assertEqual([(r["title"], r["time"], r["price"]) for r in blocks], [("The Lumberjacks", "20:00", "12"), ("Moon Boots", "21:00", "15")])
        above = read("Coming up!\n\nMoon Boots\nFri Jan 8 9pm\n\nSadie and the Hawks\nSat Jan 9 8pm")
        self.assertEqual([(r["title"], r["date"][5:]) for r in above], [("Moon Boots", "01-08"), ("Sadie and the Hawks", "01-09")])

    def test_weekly_nights(self):
        rows = read("Mondays: Industry night 8pm\nThursdays: Trivia 7:30pm")
        self.assertEqual([(r["title"], r["weekly"], r["time"]) for r in rows], [("Industry night", "monday", "20:00"), ("Trivia", "thursday", "19:30")])

    def test_accounts_are_remembered(self):
        found = read("the_den\n\nQuiz\nJan 7, 7pm", {"the_den": {"venue": VENUES[0]}})[0]
        self.assertEqual((found["venue"], found["handle"], found["title"]), (VENUES[0], "the_den", "Quiz"))

    def test_screenshots(self):
        """Words around the post: status bar, buttons, likes, picture count, post date."""
        shot = """9:41
5G
Posts
the_den
Somerville, Massachusetts
Follow
2/5
VINYL SWAP
SAT JAN 9
7PM
1,234
56
Liked by someone and others
the_den Bring your records! Sat Jan 9 at 7pm, $5 at the door
#vinyl #somerville
View all 12 comments
December 18"""
        (row,) = read(shot, {"the_den": {"venue": VENUES[0]}})
        self.assertEqual([row[k] for k in ("title", "date", "time", "venue", "handle", "check")],
                         ["VINYL SWAP".title(), "2027-01-09", "19:00", VENUES[0], "the_den", []])
        # As Apple's text recognition read a picture of a post.
        (row,) = read("9:41\n5G 87\nPosts\nverasbar\nSomerville, Massachusetts\nFollow\n1/3\nLIVE JAZZ\nNIGHT\nFRIDAY JANUARY 8\n8PM - 11PM\nO 1,234\n) 56\n> 7\n"
                      "Liked by someone and others\nverasbar &' Live jazz is back! Join us Friday, January 8th from\n8-11pm. $10 at the door.\n#jazz\nView all 12 comments\n3 days ago")
        self.assertEqual([row[k] for k in ("title", "date", "time", "end", "handle")], ["Live Jazz Night", "2027-01-08", "20:00", "23:00", "verasbar"])
        self.assertTrue(row["details"].startswith("LIVE JAZZ NIGHT"), row["details"])
        tonight = read("the_den\nKaraoke tonight at 9pm\n2 days ago")[0]
        self.assertEqual(tonight["date"], "2026-12-18")
        self.assertIn("That date has passed.", tonight["check"])
        self.assertEqual(read("Quiz\n1/9\n7pm")[0]["date"], "2027-01-09")  # the only date, so not a picture count

    def test_odd_text_is_safe(self):
        for text in ("", "🎉🎉", "@", "1/2/3/4 99/99 Feb 30", "$$$", "13:99pm", "\n" * 50, "a" * 7000, "((((", "Jan", "\\d+ [", "0/0 at 0"):
            for row in read(text):
                self.assertIsInstance(row["title"], str)


class OneTimeTest(unittest.TestCase):
    setUp, tearDown, call = test_api.ApiTest.setUp, test_api.ApiTest.tearDown, test_api.ApiTest.call

    def test_add_edit_remove(self):
        day = (datetime.now(TZ) + timedelta(days=5)).date()
        form = {"title": "Vinyl Swap", "date": day.isoformat(), "time": "19:00", "end": "01:00", "venue": "The Den", "category": "comedy", "price": "0", "handle": "@The_Den"}
        config = {**load_config(), "sources": {}, "categories": {**load_config()["categories"]}}
        with patch.object(api, "load_config", lambda: {**config, "sources": {}}), patch.object(api, "get_places", type("P", (), {"load": lambda s: {}, "save": lambda s, p: None})):
            status, data = self.call("POST", "/api/once", form)
            self.assertEqual((status, data["error"]), (200, ""))
            mine = lambda: [e for e in self.call("GET", "/api/events")[1]["events"] if e["source"] == "one-time"]
            first = mine()[0]
            self.assertEqual((first["title"], first["price"], first["url"]), ("Vinyl Swap", "0", ""))
            self.assertEqual(self.call("GET", "/api/events")[1]["once"], [first["id"]])
            self.assertEqual(self.call("PUT", f"/api/once/{data['id']}", {**form, "title": "Record Swap"})[0], 200)
            self.assertEqual([(e["title"], e["id"]) for e in mine()], [("Record Swap", first["id"])])  # stars stay
            drafts = self.call("POST", "/api/posts", {"text": f"the_den\n\nStand-up comedy\n{day:%b} {day.day}, 8pm"})[1]["drafts"]
            self.assertEqual((drafts[0]["venue"], drafts[0]["category"], drafts[0]["date"]), ("The Den", "comedy", day.isoformat()))
            for wrong in ({"title": ""}, {"date": "soon"}, {"date": "2020-01-01"}, {"time": ""}, {"time": "25:00"}, {"url": "javascript:alert(1)"}, {"price": "lots"}, {"category": "x"}):
                self.assertEqual(self.call("POST", "/api/once", {**form, **wrong})[0], 400, wrong)
            self.assertEqual(self.call("DELETE", f"/api/once/{data['id']}")[0], 200)
            self.assertEqual(mine(), [])
            self.assertEqual(self.call("DELETE", f"/api/once/{data['id']}")[0], 404)
        self.assertNotIn("one-time", added_sources.all_sources(self.flags, {**config, "sources": {}}))
