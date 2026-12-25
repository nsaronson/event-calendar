"""The page's code, checked without a browser."""
import json
import re
import shutil
import subprocess
import unittest

from social_calendar.website import previews
from tests.site import ALL_SCRIPTS, PAGE, SCRIPTS, SITE, STYLES, read

BUILT_IN = set("""if for while switch catch function return typeof await async super import of in new
    Array Boolean Date Error Event Map Math Number Object Promise Set String WeakMap URL URLSearchParams Blob ResizeObserver
    constructor delete confirm prompt fetch parseInt encodeURIComponent decodeURIComponent getSelection matchMedia MutationObserver requestAnimationFrame setTimeout clearTimeout""".split())


class SiteTest(unittest.TestCase):
    def test_every_function_called_exists(self):
        # Starring once broke because setFlag was deleted while still in use.
        code = read(ALL_SCRIPTS)
        code = re.sub(r"(?<!:)//[^\n]*|/\*.*?\*/", "", code, flags=re.S)
        code = re.sub(r'"(?:\\.|[^"\\\n])*"', '""', code)
        defined = set(re.findall(r"(?:function|class|const|let|var)\s+([\w$]+)", code))
        defined |= set(re.findall(r"([\w$]+)\s*(?:,|\)|=|\}|:)", code))  # arguments and unpacked names
        called = set(re.findall(r"(?<![\w$.])([A-Za-z_$][\w$]*)\(", code))
        self.assertEqual(called - defined - BUILT_IN, set())

    def test_no_name_is_used_twice(self):
        # The scripts share one set of names, and a second function quietly replaces the first.
        names = [n for name in ALL_SCRIPTS
                 for n in re.findall(r"^(?:async )?(?:function|class|const|let) ([\w$]+)", (SITE / name).read_text(), re.M)]
        self.assertEqual({n for n in names if names.count(n) > 1}, set())

    def test_every_id_used_is_on_the_page(self):
        page = PAGE
        ids = set(re.findall(r'id="([\w-]+)"', page))
        for name in ALL_SCRIPTS:
            used = set(re.findall(r'\$\("([\w-]+)"\)', (SITE / name).read_text()))
            made = set(re.findall(r'\.id = "([\w-]+)"', (SITE / name).read_text()))
            self.assertEqual(used - ids - made, set(), name)

    def test_every_file_is_loaded(self):
        # A new file that no page asks for would do nothing, without a word.
        self.assertEqual(sorted(ALL_SCRIPTS), sorted(f"js/{p.name}" for p in (SITE / "js").iterdir()))
        self.assertEqual(sorted(STYLES), sorted(f"css/{p.name}" for p in (SITE / "css").iterdir()))
        links = [f'<link rel="stylesheet" href="{name}">' for name in STYLES]
        self.assertIn("\n".join(links), (SITE / "privacy.html").read_text())
        self.assertEqual(previews.STYLES, "\n".join(links).replace('"css/', '"/css/'))

    def test_generic_preview_and_noindex(self):
        page = PAGE
        for tag in ('name="robots" content="noindex"', 'name="description"', 'property="og:title"', 'property="og:description"', 'property="og:image"'):
            self.assertIn(tag, page)
        self.assertNotIn("og:url", page)  # some apps open that instead, losing the part after #

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_events_are_asked_for_before_the_page_code_arrives(self):
        page, code = PAGE, read(SCRIPTS)
        early = next(s for s in re.findall(r"<script>(.*?)</script>", page, re.S) if "window.early" in s)
        self.assertLess(page.index("window.early"), page.index('rel="stylesheet"'))  # scripts after a stylesheet wait for it
        functions = [re.search(rf"^(?:async )?function {name}\(.*?\n\}}", code, re.S | re.M).group(0) for name in ("askedEarly", "api", "storedToken")]
        result = subprocess.run(["node", "-e", """
            const asked = [], window = {}, kept = {}, state = { token: null };
            const localStorage = { getItem: (k) => kept[k] ?? null };
            const signOut = () => { state.token = null; };
            let status = 200, broken = false;
            const fetch = async (path, options = {}) => {
              asked.push([options.method || "GET", path, options.headers?.Authorization || ""]);
              if (broken) { broken = false; throw new Error("offline"); }
              const refused = status === 401 && path === "/api/mine";
              return { status: refused ? 401 : 200, ok: !refused, json: async () => path };
            };
            """ + "\n".join(functions) + """
            async function visit(session, work) {
              asked.length = 0;
              kept.session = session && JSON.stringify(session);
              start();
              state.token = storedToken();
              await work();
              return asked.map((a) => a.join(" ").trim()).filter((a) => a !== "GET /api/config");
            }
            const start = () => {""" + early + """};
            const later = Date.now() / 1000 + 86400, me = { token: "s1.me", expires: later };
            (async () => {
              const out = {};
              out.guest = await visit(null, () => api("/api/public/events"));
              out.mine = await visit(me, () => Promise.all([api("/api/public/events"), api("/api/mine")]));
              out.expired = await visit({ token: "s1.old", expires: 1 }, () => api("/api/public/events"));
              out.again = await visit(null, async () => { await api("/api/public/events"); await api("/api/public/events"); });
              out.signedInSince = await visit(null, () => { state.token = "s1.new"; return Promise.all([api("/api/public/events"), api("/api/mine")]); });
              out.otherAccount = await visit(me, () => { state.token = "s1.new"; return api("/api/mine"); });
              asked.length = 0; start(); state.token = storedToken();
              out.config = [Boolean(await askedEarly("/api/config")), await askedEarly("/api/config"), asked.length];
              broken = true;
              out.failed = await visit(null, () => api("/api/public/events"));
              status = 401;
              out.refused = await visit(me, () => api("/api/mine").catch(() => { status = 200; return api("/api/public/events"); }));
              console.log(JSON.stringify(out));
            })();"""], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        public, mine = "GET /api/public/events", "GET /api/mine Bearer s1.me"
        self.assertEqual(json.loads(result.stdout), {
            "guest": [public], "mine": [public, mine], "expired": [public], "again": [public, public],
            "signedInSince": [public, "GET /api/mine Bearer s1.new"],
            "otherAccount": [public, mine, "GET /api/mine Bearer s1.new"],
            "config": [True, None, 3], "failed": [public, public], "refused": [public, mine],
        })

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_days_and_times_are_bostons(self):
        code = read(SCRIPTS)
        found = [re.search(rf"^(?:function {name}\(.*?\n\}}|const {name}\b.*?;(?= *//|\n(?![ }}])))", code, re.S | re.M).group(0)
                 for name in ("TZ", "dayFormat", "parts", "localDay", "startDays", "firstDay", "clockFormat", "timeText")]
        result = subprocess.run(["node", "-e", "\n".join(found) + """
            const starts = ["2026-12-26T01:30:00+00:00", "2026-12-25T20:30:00-05:00", "2026-07-01T00:00:00-04:00", "2026-07-01T03:59:00Z"];
            const read = () => starts.map((start) => [firstDay({ start }), timeText({ start }).replace(/\\s/g, " ")]);
            const once = read();
            console.log(JSON.stringify([once, read(), firstDay({ all_day: true, start: "2026-12-26" })]));"""], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        once, twice, all_day = json.loads(result.stdout)
        self.assertEqual(once, [["2026-12-25", "8:30 PM"], ["2026-12-25", "8:30 PM"], ["2026-07-01", "12:00 AM"], ["2026-06-30", "11:59 PM"]])
        self.assertEqual((twice, all_day), (once, "2026-12-26"))

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_filters_and_venues_have_addresses(self):
        # The page's own functions, run on a few made-up events.
        code, names = read(SCRIPTS), """TZ DAY_START dayFormat nameKeys nameKey slug clockSlug areaSlug filterAddress readWhen readClock openFilters allHiddenAt capital
            cityKey hoodKey cityList pick pickArea venueName addDays localDay today parts shortDate noFilters startFilters
            PICKED WHEN linkDates isKept isHidden hiddenWith""".split()
        parts = []
        for name in names:
            found = re.search(rf"^(?:function {name}\(.*?\n\}}|const {name}\b.*?;(?= *//|\n(?![ }}])))", code, re.S | re.M)
            self.assertTrue(found, name)
            parts.append(found.group(0))
        setup = """
            const event = (venue, city, neighborhood, category) => ({ id: venue, venue, city, neighborhood, category });
            const state = { flags: {}, hiddenVenues: new Set(["The Druid"]), hiddenSeries: new Set(), favOnly: new Set(), events: [
              event("The Druid, 1 Main St", "Cambridge", "Inman Square", "music"), event("Harry's Bar & Grill", "Boston", "Allston", "trivia"),
              event("Café Größe", "Somerville", "", "comedy")] };
            const categoryGroups = () => new Map([["Listen", ["music", "comedy"]], ["Play", ["trivia"]]]);
            const filtersChanged = () => {}, hiddenFilm = () => false, seriesKey = (e) => e.id;
        """
        run = """
            const out = {};
            for (const text of JSON.parse(process.argv[1])) {
              openFilters(text);
              const first = filterAddress(), search = state.search, showHidden = state.showHidden, passed = linkDates.passed;
              openFilters(first);
              out[text] = [first, filterAddress() === first, search, showHidden, passed];
            }
            console.log(JSON.stringify(out));
        """
        same = ["events?category=comedy&where=somerville&when=weekend", "events?not-category=trivia&where=cambridge&not-where=cambridge/inman-square",
                "events?search=jazz+%26+blues%3F&when=any&after=7pm&until=10:30pm", "events?when=next-30-days", "events?when=2099-01-08",
                "events?when=2099-01-08-to-2099-01-10", "events?when=from-2099-01-08", "events?when=until-2099-01-08", "events?after=12pm",
                "venue/the-druid", "venue/harrys-bar-and-grill?when=tonight", "venue/the-druid?when=upcoming", "venue/nowhere-special"]
        changed = {
            "events": "", "events?": "", "events?category=nope,comedy,,comedy&where=atlantis&when=someday&after=25pm&color=red": "events?category=comedy",
            "events?when=2020-01-01": "", "events?when=2099-02-30": "", "events?when=2099-01-10-to-2099-01-08": "events?when=2099-01-08-to-2099-01-10",
            "events?after=10pm&until=9pm": "", "events?search=%E0%A4%A": "events?search=%EF%BF%BD%25A", "venue/%E0%A4%A": "venue/e0-a4-a", "venue/--": "",
            "venue/THE DRUID?where=cambridge": "venue/the-druid?where=cambridge", "venue/caf%C3%A9-gr%C3%B6%C3%9Fe": "venue/cafe-gro%C3%9Fe",
            "events?search=x&distance=2&maxMiles=2&showHidden=1&home=here": "events?search=x",
        }
        result = subprocess.run(["node", "-e", setup + "\n".join(parts) + run, "--", json.dumps([*same, *changed])], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        got = json.loads(result.stdout)
        for text in same:
            self.assertEqual(got[text][:2], [text, True])
        for text, wanted in changed.items():
            self.assertEqual(got[text][:2], [wanted, True], text)
        self.assertEqual(got["venue/the-druid"][2:4], ["The Druid", True])  # it's hidden, but the link shows it
        self.assertEqual(got["venue/nowhere-special"][2:4], ["Nowhere Special", False])
        self.assertIn("Jan 1", got["events?when=2020-01-01"][4])


if __name__ == "__main__":
    unittest.main()
