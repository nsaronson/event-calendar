"""Search in Do Smth: site/search.js, run with Node on a few made-up events."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

CODE = (Path(__file__).resolve().parent.parent.parent / "site" / "search.js").read_text()


def event(title, category, venue="Somewhere, 1 Main St, Boston, MA", **more):
    names = {"comedy": "Comedy", "music": "Live Music", "theater": "Theater", "film": "Film",
             "trivia": "Trivia", "games": "Games & Socials", "community": "Community"}
    return {"title": title, "category": category, "category_name": names[category], "venue": venue, "details": "",
            "city": "", "neighborhood": "", "source": "", "price": None, "deal": "", **more}


EVENTS = [
    event("Main Stage", "comedy", "Improv Asylum, 216 Hanover St, Boston, MA", city="Boston", neighborhood="North End"),
    event("An All-New Standup Show", "comedy", "The Wilbur, 246 Tremont St, Boston, MA"),
    event("Late Night: Stand Up Battle", "community"),
    event("Bob: Stand-Up Upstairs", "community"),
    event("Sunday Karaoke", "games", "Satellite, 1 Kendall Sq, Cambridge, MA", city="Cambridge", neighborhood="Inman Square"),
    event("The Freestyle Clinic", "music"),
    event("Irish Session", "music", "The Druid, 1357 Cambridge St, Cambridge, MA", deal="Free", city="Cambridge", neighborhood="Inman Square"),
    event("Trivia at Winter Hill", "trivia", "Winter Hill Brewing, 328 Broadway, Somerville, MA", details="Free to play, on Broadway", city="Somerville"),
    event("Collage Night", "community", "Lamplighter Broadway, 284 Broadway, Cambridge, MA"),
    event("Wicked", "theater", "Citizens Opera House, 539 Washington St, Boston, MA", source="broadway-in-boston"),
    event("Coppélia", "theater", "Citizens Opera House, 539 Washington St, Boston, MA", source="boston-ballet"),
    event("Behemoth!", "film", "Somerville Theatre, 55 Davis Square, Somerville, MA", city="Somerville", price="0"),
    event("Quartet", "music", "Coogan’s Café, 171 Milk St, Boston, MA", about="Modern jazz with a magical singer"),
    event("Yo La Tengo", "music", "Paradise, 967 Commonwealth Ave, Boston, MA"),
    event("Open Mic Night", "community", "Harvard Hall, 5 Church St, Cambridge, MA", neighborhood="Harvard Square"),
    event("The Magic Show", "community", about="Comedy and music in a theater, with juggling"),
    event("Stories", "community", "Book Room, 290 Harvard St, Brookline, MA"),
]


def run(script):
    result = subprocess.run(["node", "-e", f"{CODE}\nconst events = {json.dumps(EVENTS)};\n{script}"],
                            capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


@unittest.skipUnless(shutil.which("node"), "needs Node")
class SearchTest(unittest.TestCase):
    def search(self, query):
        """The titles found, and what it looked for instead of a misspelling."""
        return run(f"""const found = searchEvents(events, {json.dumps(query)});
            console.log(JSON.stringify(found && [[...found.events].map((e) => e.title), found.instead]));""")

    def titles(self, query):
        return self.search(query)[0]

    def test_standup_however_its_written(self):
        expected = ["Main Stage", "An All-New Standup Show", "Late Night: Stand Up Battle", "Bob: Stand-Up Upstairs"]
        for query in ("stand-up", "standup", "stand up", "Stand-Up", "STANDUP"):
            self.assertCountEqual(self.titles(query), expected, query)

    def test_misspelled(self):
        self.assertEqual(self.search("karoke"), [["Sunday Karaoke"], "karaoke"])
        self.assertEqual(self.search("karoke cambridge"), [["Sunday Karaoke"], "karaoke cambridge"])
        self.assertEqual(self.search("moive"), [["Behemoth!"], "movie"])

    def test_not_taken_for_a_misspelling(self):
        self.assertEqual(self.search("karaoke")[1], "")
        self.assertEqual(self.search("tango"), [[], ""])  # not Tengo
        self.assertEqual(self.search("drud"), [[], ""])  # too short to guess
        self.assertEqual(self.search("zzqxv"), [[], ""])

    def test_free_is_a_price_not_part_of_a_word(self):
        self.assertEqual(self.titles("free music"), ["Irish Session"])
        self.assertCountEqual(self.titles("free"), ["Irish Session", "Behemoth!"])

    def test_broadway_is_shows_not_a_street(self):
        self.assertCountEqual(self.titles("broadway"), ["Wicked", "Collage Night"])

    def test_addresses(self):
        self.assertEqual(self.titles("328 broadway"), ["Trivia at Winter Hill"])
        self.assertEqual(self.titles("tremont"), ["An All-New Standup Show"])  # nothing better
        self.assertEqual(self.titles("harvard st"), ["Stories"])
        self.assertEqual(self.titles("harvard street"), ["Stories"])
        self.assertEqual(self.titles("harvard"), ["Open Mic Night"])

    def test_letter_by_letter(self):
        for end in range(3, 8):
            self.assertIn("Sunday Karaoke", self.titles("karaoke"[:end]))
        self.assertEqual(self.titles("style"), [])  # not the middle of Freestyle

    def test_every_word_in_any_order_and_field(self):
        self.assertEqual(self.titles("inman karaoke"), ["Sunday Karaoke"])
        self.assertEqual(self.titles("druid irish"), ["Irish Session"])
        self.assertEqual(self.titles("druid karaoke"), [])
        self.assertEqual(self.titles("karaoke in cambridge"), ["Sunday Karaoke"])

    def test_accents_apostrophes_and_joined_words(self):
        for query in ("coogans cafe", "Coogan's Café"):
            self.assertEqual(self.titles(query), ["Quartet"])
        self.assertEqual(self.titles("coppelia"), ["Coppélia"])
        self.assertEqual(self.titles("openmic"), ["Open Mic Night"])

    def test_words_for_kinds(self):
        for query in ("movie", "movies", "cinema", "films"):
            self.assertEqual(self.titles(query), ["Behemoth!"], query)
        self.assertEqual(self.titles("quiz"), ["Trivia at Winter Hill"])
        self.assertCountEqual(self.titles("play"), ["Wicked", "Coppélia"])  # not "Free to play"
        self.assertEqual(self.titles("ballet"), ["Coppélia"])
        self.assertCountEqual(self.titles("gig"), ["The Freestyle Clinic", "Irish Session", "Quartet", "Yo La Tengo"])
        self.assertEqual(self.titles("somerville theater"), ["Behemoth!"])

    def test_descriptions_count_least(self):
        self.assertEqual(self.titles("jazz"), ["Quartet"])
        self.assertEqual(self.titles("magic"), ["The Magic Show"])  # not "magical"
        self.assertEqual(self.titles("juggl"), ["The Magic Show"])  # nothing else has it
        for query in ("comedy", "music", "theater", "gig"):  # what it mentions, not what it is
            self.assertNotIn("The Magic Show", self.titles(query), query)

    def test_nothing_typed(self):
        for query in ("", "  ", "?!"):
            self.assertIsNone(self.search(query))
        # The page asks this as it opens, so the index isn't built until there's something to look for.
        self.assertEqual(run("""const before = [searchEvents(events, ""), searchIndexes.has(events)];
            searchEvents(events, "jazz"); console.log(JSON.stringify([...before, searchIndexes.has(events)]));"""), [None, False, True])

    def test_a_changed_category_is_noticed(self):
        self.assertEqual(run("""searchEvents(events, "comedy"); events[0].category_name = "Film"; events[0].category = "film";
            forgetSearch(events); console.log([...searchEvents(events, "comedy").events].length);"""), 1)

    def test_venue_names(self):
        self.assertEqual(run("""const by = (q) => textSearch(q);
            console.log(JSON.stringify([by("coogans")("Coogan’s, Boston"), by("ogan")("Coogan’s, Boston"), by("boston coog")("Coogan’s, Boston"),
              by("")("Anything"), by("stand up")("Standup Night"), by("standup")("Stand-Up Night")]));"""), [True, False, True, True, True, True])


if __name__ == "__main__":
    unittest.main()
