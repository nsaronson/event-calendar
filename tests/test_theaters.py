"""Performance times for the big theaters: Broadway In Boston, Boston Ballet,
the Huntington, and the Emerson Colonial (through BosTix)."""
import json
import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch

from social_calendar import sources
from social_calendar.collect import merge_duplicates
from social_calendar.model import Event, SourceResult
from social_calendar.sources import Window

NOW = datetime(2027, 1, 10, 12, tzinfo=timezone.utc)
WINDOW = Window(NOW, 200)


def serve(pages):
    def fetch(url, **_):
        return pages[url]
    return patch.object(sources, "fetch", fetch)


def times(events):
    return [e.start.strftime("%Y-%m-%d %H:%M") if e.timed else str(e.start) for e in events]


class RunTest(unittest.TestCase):
    def build(self, first, last, *stamps):
        return sources.performances(first, last, [datetime.fromisoformat(s) for s in stamps], WINDOW,
                                    source="s", uid="show", title="Show", venue="V", url="u")

    def test_one_event_per_performance(self):
        found = self.build(date(2027, 2, 2), date(2027, 2, 3), "2027-02-03T19:00", "2027-02-02T19:00", "2027-02-03T14:00", "2027-02-03T14:00")
        self.assertEqual(times(found), ["2027-02-02 19:00", "2027-02-03 14:00", "2027-02-03 19:00"])
        self.assertEqual(len({e.key for e in found}), 3)
        self.assertEqual(found[0].uid, "show")  # the run's old id, so stars on it carry over

    def test_old_id_stays_with_opening_night(self):
        # Once open, a site may list only what's left: none of those is opening night.
        found = self.build(date(2027, 1, 5), date(2027, 1, 12), "2027-01-11T19:00", "2027-01-12T19:00")
        self.assertNotIn("show", [e.uid for e in found])

    def test_run_when_times_are_missing_or_disagree(self):
        for stamps in ([], ["2027-02-02T19:00"], ["2027-01-29T19:00", "2027-02-03T19:00"], ["2027-02-03T19:00"]):
            (run,) = self.build(date(2027, 2, 2), date(2027, 2, 3), *stamps)
            self.assertEqual((run.uid, run.start, run.end), ("show", date(2027, 2, 2), date(2027, 2, 3)))


class BroadwayTest(unittest.TestCase):
    def test_times_across_new_year(self):
        def card(day, *clocks):
            return (f'<div class="performance-card__container"><span class="performance-card__date">{day}</span>'
                    f'<div class="performance-card__times">{"".join(clocks)}</div></div>')
        pages = {
            "https://boston.broadway.com/shows/": """<div class="engagement-card__content-lockup">
                <p class="engagement-card__performance-dates">Dec 31, 2026 - Jan 12, 2027</p>
                <h3><a href="https://b/x/">Show</a></h3><ul><li>Citizens Opera House</li></ul>""",
            "https://b/x/": card("Dec 31", '<a href="t">7:00pm</a>')
                + card("Jan 12", "<p class='performance-card__time'>2:00pm</p>", '<a href="t">8:00pm</a>'),
        }
        with serve(pages):
            found = sources.broadway_in_boston("b", {"theaters": ["Citizens Opera House"]}, WINDOW)
        self.assertEqual(times(found), ["2026-12-31 19:00", "2027-01-12 14:00", "2027-01-12 20:00"])


class BalletTest(unittest.TestCase):
    def test_structured_and_written_calendars(self):
        base = "https://www.bostonballet.org/performances/"
        def dance(stamp):
            return {"@type": "DanceEvent", "name": "The Nutcracker: Jan 12 at 3pm (College Night)", "startDate": stamp}
        ld = '<script type="application/ld+json">%s</script>'
        pages = {
            "https://www.bostonballet.org/": "".join(f'<a href="{base}{s}/"></a>' for s in ("spring", "the-nutcracker", "on-tour")),
            base + "the-nutcracker/": ld % json.dumps([dance("2027-01-12T15:00:00+0000"), dance("2027-01-13T19:30:00+0000")]),
            base + "spring/": '<meta property="og:title" content="Spring Experience 2027 | Three Works" />'
                "<b>PERFORMANCE CALENDAR</b><p>Saturday, May 15, 1:30 pm and 7:30 pm<br />\nSunday, May 16, 1:30 pm</p>",
            base + "on-tour/": '<meta property="og:title" content="On Tour" />',
        }
        with serve(pages):
            found = sources.boston_ballet("b", {}, WINDOW)
        self.assertEqual({e.title for e in found}, {"Boston Ballet: The Nutcracker", "Boston Ballet: Spring Experience 2027"})
        self.assertEqual(sorted(times(found)), ["2027-01-12 15:00", "2027-01-13 19:30", "2027-05-15 13:30", "2027-05-15 19:30", "2027-05-16 13:30"])


def bostix_item(slug, title, dates):
    return f'<div class="more-frm-itm"><h3>\n<a href="https://bostix.org/event/{slug}/">{title}</a></h3><p class="p-date"> {dates} </p></div>'


def bostix_event(site, *stamps, more=""):
    options = "".join(f'<option value="{s}/{s}">x</option>' for s in stamps)
    return f'<a data-activity="click-official-website" data-x="1">{site}</a><select name="dates">{options}</select>{more}'


class BostixTest(unittest.TestCase):
    AJAX = "https://bostix.org/wp-admin/admin-ajax.php?action="

    def test_every_page_of_shows_and_dates(self):
        venue = "https://bostix.org/venue/colonial/"
        more = self.AJAX + "apollo_show_more_upcoming_venue_event&page=2&current_venue_id=4&user_id=1"
        dates = self.AJAX + "apollo_get_more_offer_dates_times&page=2&event_id=9"
        thirty = [f"202702{d:02}T190000" for d in range(1, 29)] + ["20270301T190000", "20270302T190000"]
        pages = {
            venue: '<div data-target="1">' + bostix_item("wiz", "The Wiz &amp; Co", "Jan 22 - Jan 23, 2027")
                + f'<a data-sourcedata="{more}">SHOW MORE</a></div><div data-target="2">' + bostix_item("old", "Old", "Jan 3, 2027") + "</div>",
            more: json.dumps({"html": bostix_item("long", "Long", "Feb 1 - Mar 3, 2027"), "have_more": False, "url": "x"}),
            "https://bostix.org/event/wiz/": bostix_event("https://t/", "20270122T200000", "20270123T140000"),
            "https://bostix.org/event/long/": bostix_event("https://t/", *thirty, more=f'<a data-sourcedata="{dates}">'),
            dates.replace("page=2", "page=7"): json.dumps({"have_more": False, "html":
                '<div class="l-dt-tt">Wed, Mar 3, 2027</div><div class="l-dt-txt"><p>7:30 pm at Colonial</p></div>'}),
        }
        with serve(pages):
            found = sources.bostix("c", {"page": venue, "venue": "Colonial, 1 Main St"}, WINDOW)
        wiz = [e for e in found if e.title == "The Wiz & Co"]
        self.assertEqual(times(wiz), ["2027-01-22 20:00", "2027-01-23 14:00"])
        self.assertEqual((wiz[0].venue, wiz[0].url), ("Colonial, 1 Main St", "https://bostix.org/event/wiz/"))
        long = [e for e in found if e.title == "Long"]
        self.assertEqual((len(long), times(long)[-1]), (31, "2027-03-03 19:30"))
        self.assertEqual(len(found), 33)  # past shows left out

    def test_changed_page_is_an_error(self):
        with serve({"p": "<html></html>"}), self.assertRaises(ValueError):
            sources.bostix("c", {"page": "p", "venue": "V"}, WINDOW)

    def test_huntington_uses_its_own_dates(self):
        def card(slug, title, dates):
            return (f'<div class="c-event-card c-col"><a class="c-event-card__link" href="https://h/{slug}/"></a>'
                    f'<h3 class="c-col-title">{title}</h3><p class="c-event-card__date">{dates}</p>'
                    '<p class="c-event-card__venue">The Huntington Theatre, 264 Huntington Ave.</p></div>')
        pages = {
            "https://www.huntingtontheatre.org/plays-and-events/": card("north", "North", "January 21 - 22, 2027")
                + card("un", "Unorthodox", "May 6 - June 6, 2027"),
            "org": '<div data-target="1">' + bostix_item("n", "Hitchcock's North", "Jan 21 - Jan 22, 2027")
                + bostix_item("u", "Unorthodox", "Apr 29 - May 30, 2027") + "</div>",
            # The 10 AM Friday is a student matinee, not on public sale.
            "https://bostix.org/event/n/": bostix_event("https://h/north/", "20270121T190000", "20270122T100000", "20270122T190000"),
            "https://bostix.org/event/u/": bostix_event("https://h/un/", "20270429T190000", "20270530T140000"),
        }
        with serve(pages):
            found = sources.huntington("h", {"bostix": "org"}, WINDOW)
        self.assertEqual([(e.title, t) for e, t in zip(found, times(found))],
                         [("North", "2027-01-21 19:00"), ("North", "2027-01-22 19:00"), ("Unorthodox", "2027-05-06")])


class SharedShowTest(unittest.TestCase):
    def test_tommy_is_listed_once(self):
        when = datetime(2027, 5, 4, 19, tzinfo=sources.TZ)
        def result(source, venue):
            return SourceResult(source, events=[Event(source, "1", "The Who’s Tommy" if source[0] == "b" else "The Who's Tommy", when, venue, "u")])
        results = [result("emerson-colonial", "Emerson Colonial Theatre, 106 Boylston St, Boston, MA"), result("broadway-in-boston", "Emerson Colonial Theatre")]
        config = {"sources": {"broadway-in-boston": {}, "emerson-colonial": {"backup": True}}}
        self.assertEqual(merge_duplicates(results, config), 1)
        self.assertEqual([len(r.events) for r in results], [0, 1])
