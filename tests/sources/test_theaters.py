"""Performance times for the theaters: Broadway In Boston, Boston Ballet, the Huntington,
the Emerson Colonial (through BosTix), and the companies' own pages."""
import json
import unittest
from datetime import datetime, timezone

from social_calendar import main
from social_calendar.model import TZ
from social_calendar.sources import helpers, theaters
from social_calendar.sources.helpers import Window
from tests.sources import patch_fetch

NOW = datetime(2027, 1, 10, 12, tzinfo=timezone.utc)
WINDOW = Window(NOW, 100)
LONG_WINDOW = Window(NOW, 200)


def serve(pages):
    def fetch(url, **_):
        return pages[url]
    return patch_fetch(theaters, fetch)


def times(events):
    return [e.start.strftime("%Y-%m-%d %H:%M") if e.timed else str(e.start) for e in events]


ABOUT = "A clown and a cellist put on Hamlet in an hour, with the audience as the ghost."


def bostix_item(slug, title, dates):
    return f'<div class="more-frm-itm"><h3>\n<a href="https://bostix.org/event/{slug}/">{title}</a></h3><p class="p-date"> {dates} </p></div>'


def bostix_event(site, *stamps, more=""):
    options = "".join(f'<option value="{s}/{s}">x</option>' for s in stamps)
    return f'<a data-activity="click-official-website" data-x="1">{site}</a><select name="dates">{options}</select>{more}'


BOCH_LIST = """
<div class="eventItem entry home upcoming clearfix"><a :href="data.full_url">template</a></div>
<div class="eventItem entry upcoming clearfix"><div class="date">Feb 9 - 21, 2027</div>
 <h3 class="title long_title"> <a href="https://www.bochcenter.org/events/detail/beetlejuice" title="More Info">Beetlejuice</a></h3>
 <div class="h5 location">Wang Theatre</div></div>
"""
BOCH_SHOW = """
<div class="label">Ticket Prices</div> <span>Start at $49.50 at the Box Office</span>
<div id="showing_1" class="listItem"><span class="m-date__singleDate"><span class="m-date__month">Feb </span><span class="m-date__day">9</span><span class="m-date__year">, 2027</span><span class="m-date__weekday">/ Tuesday</span></span> <span class="time"> 7:30pm </span></div>
<div id="showing_2" class="listItem"><span class="m-date__month">Feb </span><span class="m-date__day">10</span><span class="m-date__year">, 2027</span> <span class="time"> TBA </span></div>
"""
SOURCES = main.load_config()["sources"]
SEASON = Window(datetime(2026, 12, 24, 12, tzinfo=timezone.utc), 270)


def at(*when):
    return datetime(*when, tzinfo=TZ)


class BroadwayTest(unittest.TestCase):
    def test_broadway_runs(self):
        page = """<div class="engagement-card__content-lockup">
        <p class="engagement-card__performance-dates">Dec 27, 2026 - Jan 24, 2027</p>
        <h3><a href="https://b/x/">Show</a></h3><ul><li>Citizens Opera House</li></ul>"""
        with patch_fetch(theaters, lambda url: page):
            (show,) = theaters.broadway_in_boston("b", {"theaters": ["Citizens Opera House"]}, WINDOW)
        self.assertEqual((str(show.start), str(show.end)), ("2026-12-27", "2027-01-24"))
        self.assertTrue(show.upcoming(NOW))  # still running on Jan 10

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
            found = theaters.broadway_in_boston("b", {"theaters": ["Citizens Opera House"]}, LONG_WINDOW)
        self.assertEqual(times(found), ["2026-12-31 19:00", "2027-01-12 14:00", "2027-01-12 20:00"])

    def test_broadway_story_and_page_description(self):
        self.assertEqual(theaters.broadway_story(f"<h2 class='x'>The Story</h2><hr><p>{ABOUT}</p></div>"), f"<hr><p>{ABOUT}</p>")
        self.assertEqual(helpers.meta_description(f'<meta property="og:description" content="{ABOUT}" />'), ABOUT)
        self.assertEqual(helpers.meta_description("<html>"), "")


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
            found = theaters.boston_ballet("b", {}, LONG_WINDOW)
        self.assertEqual({e.title for e in found}, {"Boston Ballet: The Nutcracker", "Boston Ballet: Spring Experience 2027"})
        self.assertEqual(sorted(times(found)), ["2027-01-12 15:00", "2027-01-13 19:30", "2027-05-15 13:30", "2027-05-15 19:30", "2027-05-16 13:30"])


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
            found = theaters.bostix("c", {"page": venue, "venue": "Colonial, 1 Main St"}, LONG_WINDOW)
        wiz = [e for e in found if e.title == "The Wiz & Co"]
        self.assertEqual(times(wiz), ["2027-01-22 20:00", "2027-01-23 14:00"])
        self.assertEqual((wiz[0].venue, wiz[0].url), ("Colonial, 1 Main St", "https://bostix.org/event/wiz/"))
        long = [e for e in found if e.title == "Long"]
        self.assertEqual((len(long), times(long)[-1]), (31, "2027-03-03 19:30"))
        self.assertEqual(len(found), 33)  # past shows left out

    def test_changed_page_is_an_error(self):
        with serve({"p": "<html></html>"}), self.assertRaises(ValueError):
            theaters.bostix("c", {"page": "p", "venue": "V"}, LONG_WINDOW)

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
            found = theaters.huntington("h", {"bostix": "org"}, LONG_WINDOW)
        self.assertEqual([(e.title, t) for e, t in zip(found, times(found))],
                         [("North", "2027-01-21 19:00"), ("North", "2027-01-22 19:00"), ("Unorthodox", "2027-05-06")])


class HuntingtonTest(unittest.TestCase):
    def test_huntington_productions_as_runs(self):
        def card(slug, title, dates, where):
            return (f'<div class="c-event-card c-col"><a class="c-event-card__link" tabindex="0" role="button" '
                    f'href="https://h.example/whats-on/{slug}/"></a><h3 class="c-col-title">{title}</h3>'
                    f'<p class="c-event-card__date">{dates}</p><p class="c-event-card__venue">{where}</p></div>')
        page = (card("a", "Meet the Cartozians", "February 18 - March 21, 2027", "The Calderwood Pavilion, 527 Tremont St.")
                + card("b", "Hamlet", "March 4 - 7, 2027", "The Huntington Theatre, 264 Huntington Ave.")
                + card("a", "Meet the Cartozians", "February 18 - March 21, 2027", "The Calderwood Pavilion, 527 Tremont St.")
                + card("c", "Stream", "Digital Stream", "Online")
                + card("d", "Over", "November 24 – December 13, 2026", "The Huntington Theatre, 264 Huntington Ave."))
        found = theaters.parse_huntington("h", page, Window(NOW, 400))
        self.assertEqual(
            [(e.title, e.start.isoformat(), e.end.isoformat(), e.venue) for e in found],
            [("Meet the Cartozians", "2027-02-18", "2027-03-21", "The Calderwood Pavilion, 527 Tremont St, Boston, MA"),
             ("Hamlet", "2027-03-04", "2027-03-07", "The Huntington Theatre, 264 Huntington Ave, Boston, MA")],
        )  # duplicates, streams and finished runs left out


class BochTest(unittest.TestCase):
    def test_list_and_showings(self):
        [(url, title, hall)] = theaters.parse_boch_list(BOCH_LIST)
        self.assertEqual((title, hall), ("Beetlejuice", "Wang Theatre"))
        [show] = theaters.parse_boch_show("boch", url, title, hall, BOCH_SHOW, WINDOW)
        self.assertEqual(show.start, datetime(2027, 2, 9, 19, 30, tzinfo=TZ))
        self.assertEqual((show.venue, show.price, show.details), ("Wang Theatre, Boston, MA", 49.5, "From $49.5"))


class CompaniesTest(unittest.TestCase):
    def test_art_drops_placeholders_and_finds_the_hall(self):
        def item(i, name, status="publish"):
            return {"ID": i, "post_date": "2027-01-20 19:30:00",
                    "parent": {"post_name": name, "post_status": status, "post_title": f"<p>{name.title()}</p>"}}
        import json
        page = 'var attendable = {"calendarInstances":' + json.dumps(
            [item(1, "mexodus"), item(2, "fy20-concessions", "draft"), item(3, "special-events-2040")]) + "};"
        self.assertEqual([s[1] for s in theaters.parse_art(page, WINDOW)], ["Mexodus"])
        self.assertIn("Goel", theaters.art_hall("<p>see showtimes</p><p>Goel Center for Creativity</p><footer>Loeb Drama Center</footer>"))
        self.assertIn("Loeb", theaters.art_hall("<p>see showtimes</p><p>Book Now</p>"))

    def test_lyric(self):
        page = "<h1>Peter Pan</h1><h3 class='x'>Wednesday, January 20, 2027</h3><p>2:00pm</p><p>7:30pm</p><h3>Other</h3>"
        self.assertEqual([e.start.hour for e in theaters.parse_lyric("lyric", "1", "u", page, WINDOW)], [14, 19])


class CentralSquareTest(unittest.TestCase):
    URL = "https://www.centralsquaretheater.org/calendar/buy-tickets-to-working/"

    @staticmethod
    def performance(number, title, start, status="EventScheduled"):
        return '<script type="application/ld+json">' + json.dumps({
            "@type": "Event", "@id": f"event_{number}_0", "name": title, "startDate": start, "endDate": start,
            "eventStatus": f"https://schema.org/{status}"}) + "</script>"

    def collect(self, page, index=None):
        index = index if index is not None else (
            '<a href="http://www.centralsquaretheater.org/calendar/buy-tickets-to-working/">'
            '<a href="https://www.centralsquaretheater.org/calendar/buy-tickets-to-working/">')
        asked = []

        def fetch(url, **_):
            asked.append(url)
            return index if url.endswith("/shows-events/") else page
        with patch_fetch(theaters, fetch):
            found = theaters.central_square("cst", SOURCES["central-square-theater"], SEASON)
        self.assertEqual(asked[1:], [self.URL])
        return found

    def test_performances(self):
        found = self.collect(
            self.performance(1, "Working", "2027-4-1T19:30-5:00")  # their offset ignores daylight time
            + self.performance(2, "Working (captioned)", "2027-4-4T14:00-5:00")
            + self.performance(3, "Working", "2027-4-8T19:30-5:00", "EventCancelled")
            + self.performance(4, "Working", "2026-12-1T19:30-5:00"))
        self.assertEqual([(e.uid, e.title, e.start, e.details) for e in found], [
            ("event_1_0", "Working", at(2027, 4, 1, 19, 30), ""),
            ("event_2_0", "Working", at(2027, 4, 4, 14), "Captioned")])

    def test_a_changed_site_is_a_failure(self):
        with self.assertRaises(ValueError):
            self.collect("<p>redesigned</p>")
        with self.assertRaises(ValueError), patch_fetch(theaters, lambda url, **_: "<p>redesigned</p>"):
            theaters.central_square("cst", SOURCES["central-square-theater"], SEASON)
