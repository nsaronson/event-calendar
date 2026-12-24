"""Descriptions: what's kept of a site's own words, and what must not change when they arrive."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from social_calendar import api, events, ics, prices, sources
from social_calendar.about import LIMIT, excerpt, settle
from social_calendar.collect import Deduper, categorise, load_config, run_source
from social_calendar.model import TZ, Event, SourceResult
from social_calendar.sources import Window

NOW = datetime(2027, 1, 10, 12, tzinfo=timezone.utc)
WINDOW = Window(NOW, 100)
START = datetime(2027, 1, 20, 20, tzinfo=TZ)
ABOUT = "A clown and a cellist put on Hamlet in an hour, with the audience as the ghost."


def show(title="Hamlet", source="club", venue="The Club, 1 Main St, Boston, MA", **more):
    return Event(source, "1", title, START, venue, "https://a.test/show", **{"category": "theater", **more})


class ExcerptTest(unittest.TestCase):
    def test_plain_text(self):
        self.assertEqual(excerpt("<p><b>Hamlet</b>, for one&nbsp;actor &amp; a <i>cello</i>.</p><p>It lasts an hour.</p>"),
                         "Hamlet, for one actor & a cello. It lasts an hour.")
        self.assertEqual(excerpt("&lt;p&gt;Tags escaped twice over still go.&lt;/p&gt;"), "Tags escaped twice over still go.")

    def test_cut_at_a_sentence_or_a_word(self):
        sentence = "Dr. Jane Q. Doe plays forty characters and a horse without leaving her chair. "
        self.assertEqual(excerpt(sentence * 6), (sentence * 3).strip())
        long = excerpt("wandering " * 80)
        self.assertLessEqual(len(long), LIMIT)
        self.assertTrue(long.endswith("wandering…"))
        self.assertEqual(excerpt(long), long)  # cutting again changes nothing

    def test_small_print_goes(self):
        self.assertEqual(excerpt(f"<p>18+ w/ 2-Item Suggested Minimum. Doors at 7pm / Show at 8pm. {ABOUT}</p><p>Learn more</p>"), ABOUT)
        self.assertEqual(excerpt(f"<p>{ABOUT}</p><p>Refund Policy:</p><p>All sales are final and so is this sentence.</p>"), ABOUT)
        self.assertEqual(excerpt(f"{ABOUT} IMPORTANT TO KNOW **16 years old minimum age to attend"), ABOUT)

    def test_nothing_useful_is_empty(self):
        for text in ("", "Hamlet", "Hamlet | Friday, Jan 15, 3:15 PM | The Club", "$15 admission / 7pm doors / 7:30 start / seated",
                     "<p>Hamlet</p><p>SOCIAL MEDIA: @hamlet</p><p>Presented by A Company</p>", "Live music"):
            self.assertEqual(excerpt(text, "Hamlet"), "", text)

    def test_words_that_only_look_like_small_print(self):
        for text in ("Registered nurse turned comedian Jo Doe is back.", "20+ comedians each tell one joke.", "A box office hit when it opened in 1967."):
            self.assertEqual(excerpt(text), text)

    def test_odd_data_is_left_out(self):
        event = show(about=["not", "text"])
        settle([event])
        self.assertEqual(event.about, "")

    def test_same_words_not_in_details_too(self):
        blurb = ABOUT + " " + "It has run for years in rooms like this one. " * 8
        found = [show(details=blurb[:300], about=blurb), show(details=f"Folk · 21+ · {ABOUT}", about=ABOUT),
                 show(details="From $20", about=ABOUT), show(details="$15 / 7pm doors", about="$15 / 7pm doors")]
        settle(found)
        self.assertEqual([e.details for e in found], ["", "Folk · 21+", "From $20", "$15 / 7pm doors"])
        self.assertEqual([bool(e.about) for e in found], [True, True, True, False])


class UnchangedTest(unittest.TestCase):
    """Prices and categories come out as they did before there were descriptions."""

    def collect(self, event):
        config = {**load_config(), "sources": {"club": {"type": "fake", "category": "other", "classify": True}}}
        with patch.dict(sources.SOURCE_TYPES, fake=lambda *_: [event]):
            return run_source("club", config, WINDOW).events[0]

    def test_details_are_read_before_they_move(self):
        text = f"Pay what you can. {ABOUT}"
        found = self.collect(show(category="", details=text, about=text))
        self.assertEqual((found.deal, found.details, found.about), ("Pay what you can", "", text))

    def test_description_alone_decides_nothing(self):
        found = self.collect(show(category="", about="Free admission to a night of stand-up comedy with a full band."))
        self.assertEqual((found.deal, found.category), ("", "other"))


class StoreTest(unittest.TestCase):
    CONFIG = {"categories": {"theater": {"name": "Theater", "group": "Watch"}}}

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = events.LocalStore(Path(self.dir.name) / "events.json")

    def save(self, event, days=0):
        changes = []
        counts = events.save(self.store, self.CONFIG, [SourceResult(event.source, [event])], NOW + timedelta(days=days), changes=changes)
        (item,) = self.store.load().values()
        return item, counts, changes

    def test_arriving_is_not_new_and_tells_nobody(self):
        before, _, _ = self.save(show())
        after, counts, changes = self.save(show(about=ABOUT), days=3)
        self.assertEqual((after["id"], after["first_seen"], after["about"]), (before["id"], before["first_seen"], ABOUT))
        self.assertEqual((counts["added"], counts["updated"], changes), (0, 1, []))

    def test_events_without_one_are_not_rewritten(self):
        item, _, _ = self.save(show())
        old = {k: v for k, v in item.items() if k != "about"}  # as saved before there were descriptions
        self.assertEqual(events.fingerprint({**old, "about": ""}), old["hash"])
        self.store.path.write_text("[]")
        self.store.write([old])
        self.assertEqual(self.save(show())[1]["unchanged"], 1)

    def test_kept_when_not_found_again(self):
        self.save(show(about=ABOUT))
        item, counts, _ = self.save(show(), days=1)  # its page wasn't read today
        self.assertEqual((item["about"], counts["unchanged"]), (ABOUT, 1))
        self.assertEqual(self.save(show(title="Macbeth"), days=2)[0]["about"], "")  # another show now

    def test_from_a_duplicate(self):
        kept, other = show(), show(source="listings", about=ABOUT)
        dedupe = Deduper()
        dedupe.add(SourceResult("club", [kept]))
        self.save(kept)  # saved before the duplicate turns up, as in a sync
        self.assertEqual(dedupe.add(SourceResult("listings", [other])), 1)
        existing = self.store.load()
        self.assertEqual(events.add_abouts(self.store, dedupe.described, existing), 1)
        self.assertEqual(self.store.load()[kept.key]["about"], ABOUT)
        self.assertEqual(self.save(show(), days=1)[1]["unchanged"], 1)  # and it settles there

    def test_not_from_next_door(self):
        spot = (42.373, -71.119)
        kept = show("Open Mic", geo=spot)
        dedupe = Deduper()
        dedupe.add(SourceResult("club", [kept]))
        dedupe.add(SourceResult("cellar", [show("Open Mic", source="cellar", venue="Cellar Bar", geo=spot, about=ABOUT)]))
        self.assertEqual((kept.about, dedupe.described), ("", []))

    def test_listings_and_calendar(self):
        self.save(show(about=ABOUT))
        with patch.object(events, "is_upcoming", return_value=True), patch.object(api, "is_upcoming", return_value=True):
            for mine in ({}, {self.store.load().popitem()[0]: {"star": True}}):
                self.assertEqual(api.listing(self.store, mine)["events"][0]["about"], ABOUT)
            self.save(show(title="Macbeth"))
            self.assertNotIn("about", api.listing(self.store, {})["events"][0])  # nothing sent for nothing
        self.assertIn("A clown and a cellist", ics.feed([{**self.store.load().popitem()[1], "about": ABOUT}], "x", NOW))


class ReaderTest(unittest.TestCase):
    def test_jsonld_and_its_category_text(self):
        page = ('<script type="application/ld+json">{"@type": "Event", "name": "Hamlet", "startDate": "2027-01-20T20:00:00-05:00",'
                f'"description": "{ABOUT}"}}</script>')
        (event,) = sources.parse_jsonld("club", {"venue": "The Club", "url": "https://a.test"}, page)
        self.assertEqual((event.about, event.text), (ABOUT, ABOUT))

    def test_type_words_are_not_a_description(self):
        page = ('node-event view-mode-related <a href="/calendar?event_type[]=talks" rel="tag">Talks</a>'
                '<h3 class="teaser-title"><a href="https://a.test/talk">A Talk</a></h3><div class="event-date-display">Wed, Jan 20, 7 PM</div>')
        (event,) = sources.parse_ica("ica", {}, page, WINDOW)
        self.assertEqual((event.text, event.about), ("Talks", ""))

    def test_goofs_leaves_out_stock_text(self):
        def page(text):
            return r'self.__next_f.push([1,"{\"showType\":\"Late\",\"description\":\"%s\",\"promoPhoto\":null}"])' % text
        self.assertEqual(sources.goofs_about(page(r"Two shows, \\\"early\\\" and late."), "A Night"), 'Two shows, "early" and late.')
        stock = "Our surprise headliner format brings you top-tier talent."
        self.assertEqual(sources.goofs_about(page(stock), "Secret Headliner and Friends"), stock)
        self.assertEqual(sources.goofs_about(page(stock), "Jane Doe and Friends"), "")
        self.assertEqual(sources.goofs_about("<html>", "A Night"), "")

    def test_broadway_story_and_page_description(self):
        self.assertEqual(sources.broadway_story(f"<h2 class='x'>The Story</h2><hr><p>{ABOUT}</p></div>"), f"<hr><p>{ABOUT}</p>")
        self.assertEqual(sources.meta_description(f'<meta property="og:description" content="{ABOUT}" />'), ABOUT)
        self.assertEqual(sources.meta_description("<html>"), "")


if __name__ == "__main__":
    unittest.main()
