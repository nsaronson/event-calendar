"""Which of a day's events come first: site/picks.js, run with Node on made-up days."""
import json
import random
import shutil
import subprocess
import unittest
from pathlib import Path

CODE = (Path(__file__).resolve().parent.parent.parent / "site" / "picks.js").read_text()
SUNDAY, TUESDAY, FRIDAY, SATURDAY = 0, 2, 5, 6


def row(title, category="music", at=19, **more):
    """An event at a venue of its own; `at` is the hour, or None."""
    return {"category": category, "title": title, "venue": f"{title}'s venue", "minutes": None if at is None else int(at * 60),
            "dates": 1, "edge": "", "screens": 1 if category == "film" else 0, "chain": False, "weekly": False, "pinned": False, **more}


def several(count, category="music", at=19, **more):
    return [row(f"{category} {at} {n}", category, at, **more) for n in range(count)]


def pick(rows, weekday=TUESDAY, more=(), less=(), saved=()):
    """{part: titles} and the titles of the rest. Checks that each row comes back once, itself, in time order."""
    result = subprocess.run(["node", "-e", f"""{CODE}
        const rows = {json.dumps(rows)}, before = JSON.stringify(rows);
        const {{ parts, rest }} = pickDay(rows, {{ weekday: {weekday}, more: new Set({json.dumps(list(more))}),
            less: new Set({json.dumps(list(less))}), savedVenues: new Set({json.dumps(list(saved))}) }});
        const at = (list) => list.map((r) => rows.indexOf(r));
        console.log(JSON.stringify({{ parts: parts.map((p) => [p.name, at(p.rows)]), rest: at(rest), same: before === JSON.stringify(rows) }}));"""],
        capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise AssertionError(result.stderr)
    out = json.loads(result.stdout)
    assert out["same"], "it changed the rows"
    everything = [n for _, at in out["parts"] for n in at] + out["rest"]
    assert sorted(everything) == list(range(len(rows))), "each row exactly once"
    assert all(at for _, at in out["parts"]), "no empty parts"
    for _, at in out["parts"]:
        times = [m + 1440 if m < 240 else m for m in (rows[n]["minutes"] for n in at) if m is not None]
        assert times == sorted(times), "in time order"
    return {name: [rows[n]["title"] for n in at] for name, at in out["parts"]}, [rows[n]["title"] for n in out["rest"]]


@unittest.skipUnless(shutil.which("node"), "needs Node")
class PicksTest(unittest.TestCase):
    def sizes(self, *args, **more):
        return {name: len(titles) for name, titles in pick(*args, **more)[0].items()}

    def test_parts_and_their_sizes(self):
        full = [r for at in (13, 19, 22) for c in ("music", "comedy", "theater", "sports", "games") for r in several(4, c, at)]
        for day in (SATURDAY, SUNDAY):
            self.assertEqual(self.sizes(full, day), {"Daytime": 4, "Evening": 5, "Late": 3})
        self.assertEqual(self.sizes(full, FRIDAY), {"Evening": 6, "Late": 3})
        for day in (1, 2, 3, 4):
            self.assertEqual(self.sizes(full, day), {"Evening": 8})

    def test_where_parts_begin(self):
        rows = [row("4:59", at=16 + 59 / 60), row("5:00", at=17), row("8:59", at=20 + 59 / 60), row("9:00", at=21)]
        self.assertEqual(pick(rows, SATURDAY)[0], {"Daytime": ["4:59"], "Evening": ["5:00", "8:59"], "Late": ["9:00"]})
        self.assertEqual(pick(rows, FRIDAY), ({"Evening": ["5:00", "8:59"], "Late": ["9:00"]}, ["4:59"]))
        self.assertEqual(pick(rows, TUESDAY), ({"Evening": ["5:00", "8:59", "9:00"]}, ["4:59"]))

    def test_after_midnight_is_late(self):
        rows = [row("Half past midnight", at=0.5), row("Added already", at=25), row("Eleven", at=23), row("Four", at=4)]
        self.assertEqual(pick(rows, SATURDAY)[0], {"Daytime": ["Four"], "Late": ["Eleven", "Half past midnight", "Added already"]})
        self.assertEqual(pick(rows, TUESDAY), ({"Evening": ["Eleven", "Half past midnight", "Added already"]}, ["Four"]))

    def test_nothing_on(self):
        self.assertEqual(pick([]), ({}, []))

    def test_thin_days_arent_padded(self):
        rows = [row("One-off"), *several(3, "music", dates=20, weekly=True), *several(3, "theater", dates=20), *several(3, "film", dates=8),
                *several(3, "community", dates=9)]
        parts, rest = pick(rows)
        self.assertEqual(parts, {"Evening": ["One-off"]})
        self.assertEqual(len(rest), 12)

    def test_weekly_trivia_and_no_time_are_folded(self):
        rows = [row("Session", weekly=True), row("Quiz", "trivia"), row("Sometime", at=None)]
        self.assertEqual(pick(rows, SATURDAY), ({}, ["Quiz", "Session", "Sometime"]))

    def test_comedy_is_never_weekly(self):
        parts, _ = pick([row("House show", "comedy", dates=52, weekly=True), row("Session", weekly=True)])
        self.assertEqual(parts, {"Evening": ["House show"]})

    def test_a_visiting_comic_beats_a_house_show(self):
        rows = [*several(4, "comedy", 18, dates=30), *[row(f"Visitor {n}", "comedy", 20, dates=n) for n in (1, 2, 3)]]
        self.assertEqual(pick(rows)[0], {"Evening": ["Visitor 1", "Visitor 2", "Visitor 3"]})
        house = rows[0]
        # Not even at a venue you've saved.
        self.assertNotIn(house["title"], pick(rows, saved=[house["venue"]])[0]["Evening"])

    def test_rare_films(self):
        rows = [row("Wide", "film", screens=3), row("Everywhere, at an edge", "film", screens=5, edge="opening", dates=9), row("Long", "film", dates=4, screens=1),
                row("Two theaters", "film", dates=3, screens=2)]
        self.assertEqual(pick(rows)[0], {"Evening": ["Two theaters"]})
        # The end of what a theater has listed isn't the end of the run.
        self.assertEqual(pick([row("Last listed", "film", dates=9, edge="closing")])[0], {})

    def test_small_theaters_before_chains(self):
        films = [row(f"AMC {n}", "film", 18, chain=True) for n in range(3)] + [row(f"Brattle {n}", "film", 20) for n in range(3)]
        self.assertEqual(pick(films)[0], {"Evening": ["Brattle 0", "Brattle 1", "Brattle 2"]})

    def test_a_run_opening_or_closing(self):
        rows = [row("Opens", "theater", dates=20, edge="opening"), row("Closes", "theater", dates=20, edge="closing"), row("Midway", "theater", dates=20)]
        self.assertEqual(pick(rows)[0], {"Evening": ["Closes", "Opens"]})

    def test_quiet_weekend_afternoons(self):
        rows = [row("Matinee", "theater", 14, dates=20), row("Small film", "film", 14, dates=9), row("Chain film", "film", 14, dates=9, chain=True),
                row("Wide film", "film", 14, dates=9, screens=3), row("Residency", "music", 14, dates=9)]
        self.assertEqual(pick(rows, SATURDAY)[0], {"Daytime": ["Matinee", "Small film"]})
        self.assertEqual(pick(rows, FRIDAY)[0], {})
        self.assertEqual(pick([{**r, "minutes": 19 * 60} for r in rows], SATURDAY)[0], {})
        # They only fill gaps.
        better = [row(c, c, 15) for c in ("music", "comedy", "sports", "games")]
        self.assertEqual(pick(rows + better, SATURDAY)[0], {"Daytime": ["comedy", "games", "music", "sports"]})

    def test_community_ranks_lower(self):
        others = [*several(3, "music"), *several(3, "comedy"), *several(3, "theater")]
        self.assertNotIn("Book club", pick([row("Book club", "community"), *others], SATURDAY)[0]["Evening"])
        self.assertIn("Book club", pick([row("Book club", "community"), *others[:3]], SATURDAY)[0]["Evening"])

    def test_library_programs_rank_lowest(self):
        knitting = row("Knitting 101", "community", 10, library=True)
        others = [row("Matinee", "theater", 14, dates=20), row("Band", "music", 14), row("Comic", "comedy", 14), row("Small film", "film", 14, dates=9)]
        self.assertEqual(pick([knitting, *others], SATURDAY)[1], ["Knitting 101"])
        self.assertIn("Knitting 101", pick([{**knitting, "library": False}, *others], SATURDAY)[0]["Daytime"])
        # With a place to spare it gets in, but not a second one, or one that's on a lot.
        spare = [knitting, row("Sewing 101", "community", 11, library=True), *others[:2]]
        self.assertEqual(pick(spare, SATURDAY), ({"Daytime": ["Knitting 101", "Band", "Matinee"]}, ["Sewing 101"]))
        self.assertEqual(pick([{**knitting, "dates": 4}], SATURDAY)[0], {})
        self.assertEqual(pick([{**knitting, "pinned": True}, *others], SATURDAY)[0]["Daytime"][0], "Knitting 101")

    def test_a_library_class_only_fills_an_empty_place(self):
        # Sat, Dec 26, 2026: films at two theaters, one play opening and others mid-run.
        knitting = row("Knitting 101", "community", 10, library=True)
        films = [row("Ray Gunn", "film", 12, dates=2), *[row(t, "film", at, dates=2, venue="Brattle") for t, at in (("Spirited Away", 13.75), ("Sleeping Beauty", 16.5))]]
        opening, midrun = row("Oh, Mary!", "theater", 16, dates=7, edge="opening"), row("Nutcracker", "theater", 13.5, dates=6)
        for day in ([*films, opening], [*films[:2], opening, midrun], [*films, opening, midrun]):  # a third film, a second play, both
            self.assertIn("Knitting 101", pick([knitting, *day], SATURDAY)[1])
            self.assertEqual(self.sizes([knitting, *day], SATURDAY), {"Daytime": 4})
        self.assertEqual(self.sizes([knitting, *films], SATURDAY), {"Daytime": 4})  # nothing else could
        self.assertEqual(pick([knitting], SATURDAY)[0], {"Daytime": ["Knitting 101"]})
        # Even at the same time as everything else.
        self.assertIn("Knitting 101", pick([{**r, "minutes": 720} for r in (knitting, *films[:2])], SATURDAY)[0]["Daytime"])

    def test_only_a_librarys_own_community_events(self):
        # A bookstore's talk held at a library, and a library's film, rank as usual.
        talk = row("Author talk", "community", venue="Cambridge Main Library")
        club = row("Book club", "community", 18, venue="Cambridge Main Library", library=True)
        crowd = [r for c in ("music", "comedy", "sports") for r in several(2, c)] + [row("Play", "theater")]
        self.assertEqual(pick([talk, club, *crowd])[1], ["Book club"])
        self.assertEqual(pick([row("Library film", "film", library=True), *several(3, "film", 18, dates=3)])[1], ["film 18 2"])

    def test_most_of_one_category(self):
        rows = several(9)
        self.assertEqual(self.sizes(rows), {"Evening": 3})
        self.assertEqual(self.sizes(rows, more=["music"]), {"Evening": 4})
        self.assertEqual(self.sizes(rows + several(9, "music", 22), SATURDAY), {"Evening": 3, "Late": 3})  # in each part

    def test_most_at_one_venue(self):
        rows = [row(f"{c} {at}", c, at, venue="The Jungle") for at in (14, 19, 22) for c in ("music", "comedy", "games")]
        self.assertEqual(sum(self.sizes(rows, SATURDAY).values()), 2)

    def test_no_title_twice(self):
        rows = [row("The Hunger", "film", 14), row("The Hunger (1983)", "film", 19, venue="Elsewhere"), row("The Hunger in 35mm", "film", 22, venue="Third")]
        self.assertEqual(pick(rows, SATURDAY)[0], {"Daytime": ["The Hunger"]})
        rows[2]["pinned"] = True  # the one you starred is the one shown
        self.assertEqual(pick(rows, SATURDAY)[0], {"Late": ["The Hunger in 35mm"]})

    def test_less_and_more(self):
        rows = [row("Band"), row("Comic", "comedy"), row("Starred comic", "comedy", pinned=True)]
        self.assertEqual(pick(rows, less=["comedy"]), ({"Evening": ["Band", "Starred comic"]}, ["Comic"]))
        # More of something doesn't bring back what's on every week.
        self.assertEqual(pick([row("Session", weekly=True)], more=["music"])[0], {})
        crowd = [r for c in ("comedy", "theater", "sports", "music") for r in several(4, c)]
        count = lambda parts: sum(t.startswith("music") for t in parts["Evening"])
        self.assertGreater(count(pick(crowd, SATURDAY, more=["music"])[0]), count(pick(crowd, SATURDAY)[0]))

    def test_thumbs(self):
        rows = [row("Weekly", weekly=True, dates=50, liked=True), row("Comic", "comedy", disliked=True), row("Starred", "comedy", disliked=True, pinned=True)]
        self.assertEqual(pick(rows), ({"Evening": ["Starred", "Weekly"]}, ["Comic"]))
        crowd = several(4)
        self.assertNotIn(crowd[3]["title"], pick(crowd)[0]["Evening"])
        self.assertIn(crowd[3]["title"], pick([*crowd[:3], {**crowd[3], "taste": 0.4}])[0]["Evening"])
        # Taste alone never brings back what's on every week, or beats less of a category.
        self.assertEqual(pick([row("Session", weekly=True, taste=1.4)])[0], {})
        self.assertEqual(pick([row("Band", liked=True)], less=["music"])[0], {})

    def test_saved_venues_get_a_little_help(self):
        rows = several(4)
        last = rows[-1]
        self.assertNotIn(last["title"], pick(rows)[0]["Evening"])
        self.assertIn(last["title"], pick(rows, saved=[last["venue"]])[0]["Evening"])

    def test_early_and_late_both_get_in(self):
        # Twelve as good as each other, most of them at 7: the ones at 5 and 9:30 get in too.
        kinds = ("music", "comedy", "games", "sports")
        rows = [r for c in kinds for r in several(3, c)] + [row("Late band", at=21.5), row("Early band", at=17)]
        picked = pick(rows)[0]["Evening"]
        self.assertEqual(len(picked), 8)
        self.assertIn("Late band", picked)
        self.assertIn("Early band", picked)

    def test_a_different_time_never_beats_a_rarer_event(self):
        rare = [row(f"Rare {n}", c) for n, c in enumerate(("music", "comedy", "games", "sports", "theater", "other", "festivals", "circus"))]
        self.assertEqual(len(pick(rare + [row("Late, 3 dates", "dance", 22, dates=3)])[0]["Evening"]), 8)
        self.assertNotIn("Late, 3 dates", pick(rare + [row("Late, 3 dates", "dance", 22, dates=3)])[0]["Evening"])

    def test_pinned_always_shows_and_takes_no_place(self):
        pinned = [row(f"Pinned {n}", "music", 19, venue="The Jungle", dates=40, weekly=True, pinned=True) for n in range(12)]
        others = [*several(3), *several(3, "comedy"), *several(3, "sports"), row("Jungle one", "games", venue="The Jungle")]
        without, with_them = pick(others)[0]["Evening"], pick(others + pinned)[0]["Evening"]
        self.assertEqual([t for t in with_them if not t.startswith("Pinned")], without)
        self.assertEqual(len(with_them), len(without) + 12)

    def test_pinned_at_odd_times(self):
        rows = [row("Morning", at=10, pinned=True), row("Sometime", at=None, pinned=True), row("Seven"), row("Ten", at=22)]
        self.assertEqual(pick(rows, TUESDAY)[0], {"Daytime": ["Morning"], "Evening": ["Seven", "Ten", "Sometime"]})
        self.assertEqual(pick(rows, FRIDAY)[0], {"Daytime": ["Morning"], "Evening": ["Seven", "Sometime"], "Late": ["Ten"]})
        self.assertEqual(pick([rows[1]], SATURDAY)[0], {"Evening": ["Sometime"]})

    def test_a_packed_saturday_stays_varied(self):
        rows = [r for at in (13, 19, 22) for r in [*several(20, "music", at), *several(8, "comedy", at, dates=30), *several(8, "film", at, dates=2),
                *several(4, "theater", at, dates=3), *several(6, "community", at), *several(6, "trivia", at, weekly=True)]]
        parts, _ = pick(rows, SATURDAY)
        self.assertEqual({name: len(titles) for name, titles in parts.items()}, {"Daytime": 4, "Evening": 5, "Late": 3})
        for name, titles in parts.items():
            kinds = [t.split()[0] for t in titles]
            self.assertGreaterEqual(len(set(kinds)), 3, name)
            self.assertLessEqual(max(map(kinds.count, kinds)), 2, name)

    def test_the_order_they_come_in_doesnt_matter(self):
        rows = [r for c in ("music", "comedy", "film", "community") for at in (14, 19, 22) for r in several(5, c, at)]
        expected = pick(rows, SATURDAY)
        for seed in range(3):
            self.assertEqual(pick(random.Random(seed).sample(rows, len(rows)), SATURDAY), expected)


if __name__ == "__main__":
    unittest.main()
