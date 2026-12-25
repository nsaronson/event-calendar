"""The layout of a day: site/day.js (with site/picks.js), run with Node on made-up shows."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent.parent / "site"
CODE = (SITE / "picks.js").read_text() + (SITE / "day.js").read_text()
TUESDAY, SATURDAY = 2, 6


def showing(title, category="music", at=19, **more):
    """One time of a show; `at` is the hour, or None."""
    return {"category": category, "title": title, "venue": f"{title}'s venue", "minutes": None if at is None else int(at * 60),
            "dates": 1, "edge": "", "screens": 1 if category == "film" else 0, "chain": False, "weekly": False, "library": False,
            "pinned": False, "big": False, **more}


def run(script, code=CODE):
    result = subprocess.run(["node", "-e", f"{code}\nconst out = (() => {{ {script} }})();\nconsole.log(JSON.stringify(out));"],
                            capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


def lead(showings, weekday=TUESDAY):
    return run(f"return showRow({json.dumps(showings)}, {weekday});")


def plan(shows, weekday=TUESDAY, less=()):
    """{key: part} for a dict of key: showings, in the order they're listed."""
    found = run(f"return [...planDay(new Map({json.dumps(list(shows.items()))}), {{ weekday: {weekday}, less: new Set({json.dumps(list(less))}) }})].map(([key, {{ part }}]) => [key, part]);")
    return dict(found)


@unittest.skipUnless(shutil.which("node"), "needs Node")
class DayTest(unittest.TestCase):
    def test_a_weeknight_goes_by_the_evening_show(self):
        twice = [showing("Oh, Mary!", "theater", 14), showing("Oh, Mary!", "theater", 19)]
        self.assertEqual(lead(twice)["minutes"], 19 * 60)
        self.assertEqual(lead(twice, SATURDAY)["minutes"], 14 * 60)
        self.assertEqual(plan({"mary": twice}), {"mary": "Evening"})
        self.assertEqual(plan({"mary": twice}, SATURDAY), {"mary": "Daytime"})  # once, not in both

    def test_what_you_starred_stands_for_its_show(self):
        twice = [showing("Play", "theater", 14), showing("Play", "theater", 20, pinned=True)]
        self.assertEqual(lead(twice, SATURDAY)["minutes"], 20 * 60)

    def test_a_film_goes_by_its_rarest_theater(self):
        film = [showing("Ray Gunn", "film", 18, venue="AMC", dates=8, chain=True, screens=2),
                showing("Ray Gunn", "film", 20, venue="Brattle", dates=1, screens=2)]
        self.assertEqual(lead(film)["venue"], "Brattle")
        self.assertEqual(plan({"film": film}), {"film": "Evening"})
        early = [film[0], {**film[1], "minutes": 15 * 60}]
        self.assertEqual(lead(early)["venue"], "AMC")  # nobody's off work for the other

    def test_every_show_has_one_place(self):
        shows = {f"m{i}": [showing(f"Band {i}", at=19 + i / 10)] for i in range(12)}
        shows["trivia"] = [showing("Trivia", "trivia", weekly=True, pinned=True)]
        shows["later"] = [showing("Dar", at=None)]
        found = plan(shows)
        self.assertCountEqual(found, shows)
        self.assertEqual(found["trivia"], "")  # starred or not, on its own line
        self.assertEqual(found["later"], "")
        self.assertEqual(sum(part == "Evening" for part in found.values()), 4)  # three alike, and one more for a quiet day

    def test_a_quiet_day_is_filled_to_four(self):
        run_of = lambda title, category, at=19, **more: [showing(title, category, at, dates=20, **more)]
        shows = {"trivia": run_of("Quiz", "trivia", weekly=True), "session": run_of("Session", "music", weekly=True), "sometime": run_of("Sometime", "music", None),
                 "matinee": run_of("Matinee", "theater", 14), "ballet": run_of("Ballet", "theater"), "play": run_of("Play", "theater"),
                 "indie": run_of("Indie", "film", 20, screens=2), "small": run_of("Small", "film", 21), "dune": run_of("Dune", "film", 18, big=True, screens=5)}
        picked = lambda *args, **more: {key for key, part in plan(*args, **more).items() if part}
        self.assertEqual(picked(shows), {"ballet", "play", "indie", "small"})
        self.assertEqual(picked({k: v for k, v in shows.items() if k != "play"}), {"ballet", "indie", "small", "dune"})  # big releases last
        self.assertEqual(picked(shows, less=["film"]), {"ballet", "play"})
        self.assertEqual(picked({k: shows[k] for k in ("trivia", "session", "sometime", "matinee")}), set())
        self.assertIn("matinee", picked(shows, weekday=SATURDAY))
        # Only up to four, counting what's picked; more than that already is left alone.
        bands = {f"b{n}": [showing(f"Band {n}", ("music", "comedy", "sports", "games")[n])] for n in range(4)}
        self.assertEqual(picked({**shows, **bands}), set(bands))
        self.assertEqual(len(picked({**shows, "b0": bands["b0"]})), 4)

    def test_a_filled_day_is_still_in_time_order(self):
        shows = {t: [showing(t, c, at, dates=20)] for t, c, at in [("late", "theater", 21.5), ("early", "film", 18), ("noon", "theater", 12)]}
        shows["seven"] = [showing("seven", at=19)]
        self.assertEqual(list(plan(shows, SATURDAY).items()), [("noon", "Daytime"), ("early", "Evening"), ("seven", "Evening"), ("late", "Late")])

    def test_folds(self):
        for row, wanted in [(showing("a", "trivia", None, weekly=True), "trivia"), (showing("b", weekly=True), "weekly"), (showing("c", "film", None), "time"),
                            (showing("d", "film"), "film"), (showing("e", "sports"), "sports"), (showing("f", at=None), "time")]:
            self.assertEqual(run(f"return foldOf({json.dumps(row)});"), wanted)

    def test_edges_of_a_run(self):
        days = [f"2026-12-{d}" for d in range(26, 31)]
        found = run(f"const days = {json.dumps(days)}; return [...days.map((d) => edgeOf(days, d, '2026-12-25')), edgeOf(days, days[0], days[0]), edgeOf(days.slice(0, 3), days[2], '2026-12-25')];")
        self.assertEqual(found, ["opening", "opening", "", "closing", "closing", "", ""])

    def test_trivia_order(self):
        rows = [{"name": "early", "minutes": 1080, "pinned": False, "miles": None}, {"name": "far", "minutes": 1100, "pinned": False, "miles": 3},
                {"name": "near", "minutes": 1200, "pinned": False, "miles": 0.4}, {"name": "starred", "minutes": 1260, "pinned": True, "miles": 9}]
        names = lambda rows: run(f"return triviaOrder({json.dumps(rows)}).map((x) => x.name);")
        self.assertEqual(names(rows), ["starred", "near", "far", "early"])
        self.assertEqual(names([{**row, "miles": None} for row in reversed(rows)]), ["starred", "early", "far", "near"])  # no address: by time

    def test_what_thumbs_say(self):
        signal = lambda way, show, venue="Vera's", category="music": {"dir": way, "show": show, "venue": venue, "category": category}
        def taste(signals, **show):
            return run(f"return tasteFor({json.dumps(signals)})({json.dumps({'show': 'x', 'venue': 'x', 'category': 'x', **show})});")
        likes = [signal(1, "DJ")] * 5  # five dates of one show count once
        self.assertEqual(taste(likes, show="DJ", venue="Vera's", category="music"), {"liked": True, "disliked": False, "taste": 0.55})
        self.assertEqual(taste(likes, category="music"), {"liked": False, "disliked": False, "taste": 0.15})
        self.assertEqual(taste([signal(-1, "DJ")], show="DJ")["disliked"], True)
        many = [signal(-1, f"Show {n}") for n in range(20)]
        self.assertAlmostEqual(taste(many, venue="Vera's", category="music")["taste"], -1.4)  # it stays gentle
        self.assertEqual(taste([]), {"liked": False, "disliked": False, "taste": 0})

    def test_not_for_you_isnt_used_to_fill_a_quiet_day(self):
        shows = {"ballet": [showing("Ballet", "theater", dates=20, disliked=True)], "play": [showing("Play", "theater", dates=20)]}
        self.assertEqual(plan(shows), {"play": "Evening", "ballet": ""})

    def test_liked_trivia_and_films_first(self):
        rows = [{"name": "no", "minutes": 1080, "pinned": False, "miles": 0.1, "disliked": True}, {"name": "near", "minutes": 1080, "pinned": False, "miles": 1},
                {"name": "liked", "minutes": 1080, "pinned": False, "miles": 5, "liked": True}]
        self.assertEqual(run(f"return triviaOrder({json.dumps(rows)}).map((x) => x.name);"), ["liked", "near", "no"])
        films = [{**row, "theaters": 1} for row in rows]
        self.assertEqual(run(f"return {json.dumps(films)}.sort(filmOrder).map((x) => x.name);"), ["liked", "near", "no"])

    def test_film_order(self):
        films = [{"name": n, "theaters": t, "pinned": p} for n, t, p in [("Dune", 5, False), ("Zed", 1, False), ("Alice", 1, False), ("Werwulf", 4, True)]]
        self.assertEqual(run(f"return {json.dumps(films)}.sort(filmOrder).map((x) => x.name);"), ["Werwulf", "Alice", "Zed", "Dune"])

    def test_words(self):
        self.assertEqual(run("return [someNames(['a', 'b']), someNames(['a', 'b', 'c', 'd', 'e'])];"), ["a, b", "a, b, c and 2 more"])
        self.assertEqual(run("return ['Trivia at Kings', 'Pub Quiz', 'Indie Trivia at Aeronaut', 'Brewery Trivia'].map(triviaKind);"),
                         ["", "", "Indie Trivia", "Brewery Trivia"])

    def test_big_releases(self):
        # The page's own functions: AMC on any date makes a film a big release, unless that's a remake of it.
        code = (SITE / "app.js").read_text()
        names = "venueName filmTitles filmParts filmKey isRemake isChain filmListings isBigRelease".split()
        found = [re.search(rf"^(?:function {name}\(.*?\n\}}|const {name}\b.*?;(?= *//|\n))", code, re.S | re.M) for name in names]
        self.assertTrue(all(found))
        listed = [("Dune: Part Three", "AMC Assembly Row 12, 1 St"), ("Dune: Part Three in 70mm", "Coolidge, 2 St"), ("Hexed (2026)", "AMC Assembly Row 12, 1 St"),
                  ("Hexed (1993)", "Brattle, 3 St"), ("Minotaur", "Coolidge, 2 St")]
        setup = "\n".join(x.group(0) for x in found) + f"""
            const films = {json.dumps([{"title": t, "venue": v} for t, v in listed])}, state = {{ films: new Map() }};
            for (const e of films) state.films.set(filmKey(e), [...(state.films.get(filmKey(e)) || []), e]);"""
        self.assertEqual(run("return films.map(isBigRelease);", setup), [True, True, True, False, False])

    def test_hiding_a_third_day_offers_them_all(self):
        def offer(hidden, now, left, asked=0):
            showings = [{"day": d, "hidden": True, "now": False, "left": False} for d in hidden] + \
                       [{"day": d, "hidden": True, "now": True, "left": False} for d in now] + \
                       [{"day": d, "hidden": False, "now": False, "left": True} for d in left]
            return run(f"return daysToOffer({json.dumps(showings)}, {asked});")
        self.assertEqual(offer([], [1], [2, 3, 4]), 0)
        self.assertEqual(offer([1], [2], [3, 4]), 0)
        self.assertEqual(offer([1, 2], [3], [4]), 3)
        self.assertEqual(offer([1] * 20, [2] * 20, [3, 4]), 0)  # days, not showings
        self.assertEqual(offer([1, 1, 2], [3, 3, 3], [4]), 3)
        self.assertEqual(offer([1, 2, 3], [3], [4]), 0)  # one more time on a day already counted
        self.assertEqual(offer([1, 2], [3], []), 0)  # nothing left to hide
        self.assertEqual(offer([1, 2], [3], [3]), 0)  # only other times that same day
        self.assertEqual(offer([1, 2], [3], [2]), 3)  # a day that was only partly hidden
        # Ignored at three: quiet for two more, then again.
        self.assertEqual([offer(list(range(1, n)), [n], [99], 3) for n in (4, 5, 6)], [0, 0, 6])
        self.assertEqual(offer(list(range(1, 12)), [12], [99]), 12)  # hidden on earlier visits


if __name__ == "__main__":
    unittest.main()
