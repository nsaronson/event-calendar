"""Polite fetching, free/cheap detection, and the readers added for film,
museums, markets and city events."""
import json
import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch

from social_calendar import http, main, prices, sources
from social_calendar.collect import categorise, merge_duplicates, run_source
from social_calendar.model import TZ, Event, SourceResult
from social_calendar.sources import Window

NOW = datetime(2027, 1, 10, 12, tzinfo=timezone.utc)
WINDOW = Window(NOW, 100)


class RobotsTest(unittest.TestCase):
    TEXT = """
User-agent: Googlebot
Disallow: /

User-agent: *
Disallow: /showtimes?
Disallow: /collections/*sort_by*
Disallow: /private/
Allow: /private/ok$
Disallow:
"""

    def allowed(self, path):
        return http.path_allowed(http.parse_robots(self.TEXT), path)

    def test_rules(self):
        self.assertTrue(self.allowed("/showtimes"))
        self.assertFalse(self.allowed("/showtimes?date=2027-01-01"))
        self.assertFalse(self.allowed("/collections/events?sort_by=price"))
        self.assertTrue(self.allowed("/collections/events"))
        self.assertFalse(self.allowed("/private/x"))
        self.assertTrue(self.allowed("/private/ok"))  # longer Allow wins
        self.assertFalse(self.allowed("/private/ok/more"))  # $ anchors the end

    def test_crawl_delay(self):
        self.assertEqual(http.crawl_delay("User-agent: *\nCrawl-delay: 3\n"), 3)
        self.assertEqual(http.crawl_delay("User-agent: *\nCrawl-delay: 3\nUser-agent: social-calendar\nCrawl-delay: 1\n"), 1)
        self.assertEqual(http.crawl_delay("User-agent: *\nCrawl-delay: 600\n"), http.MAX_CRAWL_DELAY)
        self.assertEqual(http.crawl_delay("User-agent: *\nDisallow: /x\n"), 0)

    def test_named_group_beats_star(self):
        rules = http.parse_robots("User-agent: *\nDisallow: /\n\nUser-agent: social-calendar\nAllow: /\n")
        self.assertTrue(http.path_allowed(rules, "/anything"))

    def test_none_published(self):
        self.assertTrue(http.path_allowed(None, "/x"))
        self.assertTrue(http.path_allowed(http.parse_robots("# nothing\n"), "/x"))

    def test_fetch_refuses_disallowed(self):
        http.reset()
        with patch.object(http, "_get", return_value="User-agent: *\nDisallow: /no\n") as get:
            self.assertRaises(http.Disallowed, http.fetch, "https://example.com/no/page")
            self.assertEqual(get.call_count, 1)  # only robots.txt was read
        http.reset()

    def test_cached_within_a_run(self):
        http.reset()
        with patch.object(http, "_get", side_effect=["", "page"]) as get:
            self.assertEqual(http.fetch("https://example.com/a"), "page")
            self.assertEqual(http.fetch("https://example.com/a"), "page")
            self.assertEqual(get.call_count, 2)  # robots.txt + the page once
        http.reset()


class DealTest(unittest.TestCase):
    def deal(self, title, details="", text="", price=None):
        return prices.deal(Event("s", "1", title, NOW, "v", "u", details=details, text=text, price=price))

    def test_wording(self):
        self.assertEqual(self.deal("Open Mic", details="Free admission"), "Free")
        self.assertEqual(self.deal("Folk Night (FREE)"), "Free")
        self.assertEqual(self.deal("Jazz", text="Pay what you can at the door"), "Pay what you can")
        self.assertEqual(self.deal("Sliding scale $5-20 benefit"), "Pay what you can")
        self.assertEqual(self.deal("DJ Night", details="No cover"), "No cover")

    def test_prices(self):
        self.assertEqual(self.deal("Show", price=0), "Free")
        self.assertEqual(self.deal("Show", price=10), "$10")
        self.assertEqual(self.deal("Show", price=15), "")
        self.assertEqual(self.deal("Show", details="$8 adv / $10 door"), "")  # text amounts aren't trusted
        self.assertEqual(self.deal("Trivia", details="Win a $10 gift card. $3 drafts"), "")
        self.assertEqual(self.deal("Trivia", details="Free @Sporcle trivia every Tuesday"), "Free")

    def test_not_free(self):
        self.assertEqual(self.deal("Gluten-free baking night", price=40), "")
        self.assertEqual(self.deal("Concert", text="Free parking behind the venue"), "")
        self.assertEqual(self.deal("Concert", text="free drink with your ticket", price=30), "")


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


class BochTest(unittest.TestCase):
    def test_list_and_showings(self):
        [(url, title, hall)] = sources.parse_boch_list(BOCH_LIST)
        self.assertEqual((title, hall), ("Beetlejuice", "Wang Theatre"))
        [show] = sources.parse_boch_show("boch", url, title, hall, BOCH_SHOW, WINDOW)
        self.assertEqual(show.start, datetime(2027, 2, 9, 19, 30, tzinfo=TZ))
        self.assertEqual((show.venue, show.price, show.details), ("Wang Theatre, Boston, MA", 49.5, "From $49.5"))


class FilmTest(unittest.TestCase):
    def test_coolidge_film_page(self):
        page = """<h1 class="title">Paper Tiger (2026)</h1>
        <span class="film-program__title">New Release</span>
        <div class="node__content"><div class="film-showtime-list">
          <div class="datepicker"><span class="datepicker__date">1/9</span></div>
          <span class="showtime-ticket__time">7:00pm</span>
          <div class="datepicker"><span class="datepicker__date">1/12</span></div>
          <span class="showtime-ticket__time">4:05pm</span><span class="showtime-ticket__time">9:30pm</span>
        </div></section>"""
        found = sources.parse_coolidge_film("coolidge", "/films/paper-tiger", page, WINDOW)
        self.assertEqual([e.start.strftime("%m-%d %H:%M") for e in found], ["01-12 16:05", "01-12 21:30"])
        self.assertEqual((found[0].title, found[0].details), ("Paper Tiger (2026)", "New Release"))

    THEATRE = """<article id="post-1" class="post-1 wp_theatre_prod category-{kind}">
        <span>Duration: 120</span><div class="production-synopis"><p>Folk quartet
        in concert</p></div><!-- .entry-content --></article>
        <script type="application/ld+json">[{dates}]</script>
        <div class="wpt_listing wpt_context_production_events">{tickets}</div></main>"""

    def theatre(self, kind, title, showings):
        """showings: (ISO start, date as listed, time as listed, room, status)"""
        dates = ",".join('{"@type": "Event", "name": "%s", "startDate": "%s", "text": "a\nb"}' % (title, s[0]) for s in showings)
        tickets = "".join(
            f'<div class="wp_theatre_event"><div class="wp_theatre_event_date wp_theatre_event_startdate">{day}</div>'
            f'<div class="wp_theatre_event_time wp_theatre_event_starttime">{time}</div><div class="wp_theatre_event_venue"> {room}</div>'
            f'<div class="wp_theatre_event_remark">35mm</div><span class="x wp_theatre_event_tickets_status_{status}"></span></div>'
            for _, day, time, room, status in showings if day)
        page = self.THEATRE.replace("{kind}", kind).replace("{dates}", dates).replace("{tickets}", tickets)
        return sources.parse_wp_theatre("st", {"venue": "Somerville Theatre"}, "https://t.example/production/x/", page, WINDOW)

    def test_wp_theatre_film(self):
        found = self.theatre("movie", "Werwulf", [
            ("2026-11-01T19:00", "", "", "", ""),  # over: only in the structured data
            ("2027-01-15T14:00", "Friday January 15", "2:00 pm", "Cinema 2", "soldout"),
            ("2027-01-15T14:00", "Friday January 15", "2:00 pm", "Cinema 3", "onsale"),
            ("2027-01-16T19:15", "Saturday January 16", "7:15 pm", "Cinema 3", "soldout"),
            ("2027-01-17T19:15", "Sunday January 17", "7:15 pm", "Cinema 3", "cancelled")])
        self.assertEqual([(e.start.strftime("%m-%d %H:%M"), e.details) for e in found],
                         [("01-15 14:00", "35mm · Cinema 2 · Cinema 3"), ("01-16 19:15", "35mm · Cinema 3 · Sold out")])
        self.assertEqual((found[0].category, found[0].end.hour, found[0].start.tzinfo), ("film", 16, TZ))

    def test_wp_theatre_live_show(self):
        [e] = self.theatre("live-show", "DAKHABRAKHA", [("2027-01-29T20:00", "Friday January 29", "8:00 pm", "", "onsale")])
        self.assertEqual((e.title, e.category, e.text), ("Dakhabrakha", "", "Folk quartet in concert"))

    def test_wp_theatre_unreadable_page_fails(self):
        # Rather than looking like every date was cancelled.
        feed = "<rss><item><title>X</title><link>https://t.example/production/x/</link></item></rss>"
        with patch.object(sources, "fetch", side_effect=[feed, "<html>Checking your browser</html>"]):
            with self.assertRaises(ValueError):
                sources.wp_theatre("st", {"url": "https://t.example", "venue": "T"}, WINDOW)

    def test_harvard_film_archive(self):
        page = """<div class="grid-3 m-calendar__spot--event event"><a href="/calendar/tale-of-cinema-2027-01" class="event__link"></a>
          <div class="event__series"> The Seasons of Hong Sangsoo </div>
          <div class="event__time"><time datetime="2027-01-16 20:45:00"><span>8:45 pm</span></time></div>
          <h5 class="event__title">Tale of Cinema</h5><div class="event__info"> Directed by Hong Sangsoo, 2005 </div>
          <span class="tooltip">Screening on Film</span></div>"""
        [e] = sources.parse_hfa("hfa", page, WINDOW)
        self.assertEqual((e.title, e.start.hour, e.details), ("Tale of Cinema", 20, "Directed by Hong Sangsoo, 2005 · Screening on Film"))


class CrystalBallroomTest(unittest.TestCase):
    @staticmethod
    def card(slug, title, day, times, extra=""):
        return (f'<article id="event-1" class="event"><h2 class="entry-title"><a href="https://c.example/events/{slug}/" rel="bookmark">{title}</a></h2>'
                f'<div class="event-meta"> <span> {day} </span> <span> {times} </span> <span> All Ages </span></div>'
                f'<div class="event-link">{extra}</div></article>')

    def test_listing(self):
        page = '<div id="event-listings">' + "".join([
            self.card("saha", "Global Arts Live Presents: SAHA GNAWA", "Sat, Feb 6, 2027", 'Show 8:00 pm <span class="meta-divider"></span> Doors 7:00 pm'),
            self.card("fest", "NICE, a fest", "Fri, Mar 5, 2027", "Show <span></span> Doors"),
            self.card("off", "Gone Band", "Sun, Feb 7, 2027", "Show 8:00 pm", "Cancelled"),
            self.card("old", "Old Band", "Sat, Jan 2, 2027", "Show 8:00 pm")]) + "</div></main>"
        saha, fest = sources.parse_crystal_ballroom("cb", {"title_drop": ["^Global Arts Live presents:?"]}, page, WINDOW)
        self.assertEqual((saha.title, saha.start, saha.details), ("Saha Gnawa", datetime(2027, 2, 6, 20, tzinfo=TZ), "Doors 7:00 pm · All Ages"))
        self.assertEqual((fest.title, fest.start), ("NICE, a fest", date(2027, 3, 5)))  # time not announced

    def test_same_time_as_the_theatre_downstairs(self):
        when, spot = datetime(2027, 1, 16, 20, tzinfo=TZ), (42.39669, -71.12245)
        def show(source, title, venue):
            return Event(source, title, title, when, venue, "https://x.example", geo=spot)
        rows = [SourceResult("a", [show("a", "Oso Oso", "Crystal Ballroom, 55 Davis Square")]),
                SourceResult("b", [show("b", "Dakhabrakha", "Somerville Theatre, 55 Davis Square")])]
        self.assertEqual(merge_duplicates(rows, {"sources": {}}), 0)


class IcaTest(unittest.TestCase):
    PAGE = """<div class="ds-1col node node-event view-mode-related clearfix">
      <a href="/calendar?event_type[]=free" rel="tag">Free</a>
      <h3 class="teaser-title"> <a href="https://www.icaboston.org/events/ica-free-thursday-night/"> ICA Free Thursday Night </a> </h3>
      <div class="event-date-display"> Thu, Jan 14, 2027, 5–9 PM </div>
      <div class="event-date-display"> Thu, Jan 21, 2027 </div></div>
    <div class="ds-1col node node-event view-mode-related clearfix">
      <a href="/calendar?event_type[]=ica-kids" rel="tag">ICA Kids</a>
      <h3 class="teaser-title"> <a href="https://www.icaboston.org/events/play-date/"> Play Date </a> </h3>
      <div class="event-date-display"> Sun, Jan 17, 2027, 11 AM–3 PM </div></div>"""

    def test_types_skip_and_free(self):
        settings = {"types": {"Free": "community"}, "skip": ["ICA Kids"]}
        [e] = sources.parse_ica("ica", settings, self.PAGE, WINDOW)  # no-time date and kids event dropped
        self.assertEqual((e.title, e.start.hour, e.category, e.price), ("ICA Free Thursday Night", 17, "community", 0.0))


class GoofsMemoryTest(unittest.TestCase):
    def test_remembers_titles(self):
        sitemap = ("<loc>https://goofscomedy.com/p/show/2027-01-11-2000</loc>"
                   "<loc>https://goofscomedy.com/p/show/2027-02-20-2000</loc>")
        asked = []

        def fake_fetch(url, **kw):
            if url.endswith("sitemap.xml"):
                return sitemap
            asked.append(url)
            return f"<title>Show {url[-15:-5]} - Jan 11, 2027 | Goofs Comedy Club</title>"

        settings = {"_memory": {}}
        with patch.object(sources, "fetch", fake_fetch):
            first = sources.goofs("goofs", settings, WINDOW)
            self.assertEqual(len(asked), 2)
            asked.clear()
            second = sources.goofs("goofs", settings, WINDOW)
        self.assertEqual(asked, ["https://goofscomedy.com/p/show/2027-01-11-2000"])  # only the one coming up soon
        self.assertEqual([e.title for e in first], [e.title for e in second])


class SomervilleTest(unittest.TestCase):
    def test_listing(self):
        page = """<div class="views-row"><a href="/events/2027/01/16/festivus" hreflang="en">Festivus</a>
          <time  datetime="2027-01-16T17:00:00Z">Sat</time> <time datetime="2027-01-16T19:00:00Z">Sat</time>
          <div class="views-field views-field-body"><div class="field-content">Airing of grievances</div></div></div>"""
        [(path, title, start, end, blurb)] = sources.parse_somerville_list(page)
        self.assertEqual((title, start.astimezone(TZ).hour, end.astimezone(TZ).hour, blurb), ("Festivus", 12, 14, "Airing of grievances"))

    def test_weekly_season_and_skips(self):
        settings = {"title": "Market", "weekday": "saturday", "time": "09:30", "venue": "Armory", "url": "u",
                    "from": "2027-01-16", "until": "2027-02-06", "skip_dates": ["2027-01-23"], "price": 0}
        found = sources.weekly("m", settings, WINDOW)
        self.assertEqual([e.day for e in found], [date(2027, 1, 16), date(2027, 1, 30), date(2027, 2, 6)])
        self.assertEqual(found[0].price, 0)


class VenueSitesTest(unittest.TestCase):
    """Readers for the clubs' and theaters' own websites."""

    def test_tribe_pages_skips_and_prices(self):
        def event(i, title, cost="", kinds=()):
            return {"id": i, "title": title, "start_date": "2027-01-15 20:00:00", "end_date": "2027-01-15 22:30:00",
                    "all_day": False, "url": f"https://x.test/{i}", "cost": cost, "description": "<p>Hi</p>",
                    "categories": [{"name": k} for k in kinds]}
        pages = [{"total_pages": 2, "events": [event(1, "Rock &#038; Roll", "$12 &#8211; $20", ["Standup Comedy"])]},
                 {"total_pages": 2, "events": [event(2, "No Event Tonight-Check Our Calendar"), event(3, "Free one", "Free")]}]
        settings = {"site": "https://x.test", "venue": "X, 1 Main St", "skip": ["^no event tonight"],
                    "types": {"Standup Comedy": "comedy"}}
        with patch.object(sources, "fetch_json", side_effect=pages):
            first, second = sources.tribe("x", settings, WINDOW)
        self.assertEqual((first.title, first.price, first.category, first.start.hour), ("Rock & Roll", 12.0, "comedy", 20))
        self.assertEqual((second.title, second.price), ("Free one", 0.0))

    def test_passim(self):
        page = """{title: "Ain\\'t \\"It\\" Fun",postID: "1",start: "2027-01-20T19:30:00+0000",date: "2027-01-20",
          link: "https://p.test/a/",showtime: "7:30PM",categories: "Folk,Holiday"},
          {title: "Duo at Arrow Street Arts",date: "2027-01-21",link: "https://p.test/b/",showtime: "7PM",categories: ""}"""
        first, away = sources.parse_passim("passim", page, WINDOW)
        self.assertEqual((first.title, first.start.hour, first.start.minute, first.details), ("Ain't \"It\" Fun", 19, 30, "Folk, Holiday"))
        self.assertTrue(away.venue.startswith("Arrow Street Arts"))
        with self.assertRaises(ValueError):
            sources.parse_passim("passim", "<html>redesigned</html>", WINDOW)

    def test_sinclair_uses_show_time_and_remembers_it(self):
        listing = """<div class="entry clearfix"><h3 class="t"><a href="https://s.test/events/detail/9">Band &amp; Co</a></h3>
          <span class="date"> Wed, Jan 20, 2027 </span><span class="time">Doors 7:00 PM</span><span class="age">18 & Over</span></div>"""
        detail = '<label class="event_time">Time</label> <span>8:00 PM</span>'
        memory = {}
        with patch.object(sources, "fetch", side_effect=[listing, detail]):
            (event,) = sources.sinclair("sinclair", {"_memory": memory}, WINDOW)
        self.assertEqual((event.title, event.start.hour), ("Band & Co", 20))
        with patch.object(sources, "fetch", side_effect=[listing]) as again:  # the show's page isn't read twice
            (event,) = sources.sinclair("sinclair", {"_memory": memory}, WINDOW)
        self.assertEqual((event.start.hour, again.call_count), (20, 1))

    def test_art_drops_placeholders_and_finds_the_hall(self):
        def item(i, name, status="publish"):
            return {"ID": i, "post_date": "2027-01-20 19:30:00",
                    "parent": {"post_name": name, "post_status": status, "post_title": f"<p>{name.title()}</p>"}}
        import json
        page = 'var attendable = {"calendarInstances":' + json.dumps(
            [item(1, "mexodus"), item(2, "fy20-concessions", "draft"), item(3, "special-events-2040")]) + "};"
        self.assertEqual([s[1] for s in sources.parse_art(page, WINDOW)], ["Mexodus"])
        self.assertIn("Goel", sources.art_hall("<p>see showtimes</p><p>Goel Center for Creativity</p><footer>Loeb Drama Center</footer>"))
        self.assertIn("Loeb", sources.art_hall("<p>see showtimes</p><p>Book Now</p>"))

    def test_lyric(self):
        page = "<h1>Peter Pan</h1><h3 class='x'>Wednesday, January 20, 2027</h3><p>2:00pm</p><p>7:30pm</p><h3>Other</h3>"
        self.assertEqual([e.start.hour for e in sources.parse_lyric("lyric", "1", "u", page, WINDOW)], [14, 19])


class SiteConfigTest(unittest.TestCase):
    """Changing config.toml must never blank a running site."""

    def test_unknown_types_and_half_saved_files(self):
        import tempfile
        from pathlib import Path
        from social_calendar import api, collect
        good = '[categories.music]\nname = "Music"\n[sources.a]\ntype = "jsonld"\ncategory = "music"\n'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.toml"
            read = lambda strict: collect.load_config(path, strict=strict)
            with patch.object(api, "read_config", side_effect=read), patch.dict(api._last_good, clear=True):
                path.write_text(good + '[sources.b]\ntype = "brand_new"\ncategory = "music"\n')
                self.assertEqual(list(api.load_config()["sources"]), ["a"])
                with self.assertRaises(ValueError):
                    collect.load_config(path)  # the sync still refuses
                path.write_text(good + "[sources.b")
                self.assertEqual(list(api.load_config()["sources"]), ["a"])


class PresentersTest(unittest.TestCase):
    """Global Arts Live, Handel and Haydn, Eventbrite cities, monthly nights."""

    @staticmethod
    def times(*values):
        return "".join(f'<span class="date-display-single" property="dc:date" content="{v}">x</span>' for v in values)

    def row(self, number, title, venue, *times, body="Songs from afar... "):
        return f"""<li class="views-row views-row-1"><a class="event-links" href="/content/event_page/{number}/">{title}</a>
          {self.times(*times)}<a href="/content/venue/hall">{venue}</a>
          <div class="views-field views-field-body"> <span class="field-content">{body}<a href="/x">MORE</a></span></div></li>"""

    def test_global_arts_live_reads_runs_once(self):
        first, middle, last = "2027-01-21T20:00:00-05:00", "2027-01-22T20:00:00-05:00", "2027-01-23T15:00:00-05:00"
        page = (self.row(1, "THE BAND OF GOLD", "Old Hall", "2027-01-20T19:30:00-05:00")
                + self.row(2, "LEAPERS", "New Hall", first, last, body="A dance company ")
                + self.row(3, "GONE", "Old Hall", "2027-01-20T19:30:00-05:00", body="CANCELLED "))
        settings = {"_memory": {}, "venues": {"Old Hall": "Old Hall, 1 Main St, Somerville, MA"}}
        with patch.object(sources, "fetch", side_effect=[page, self.times(first, middle, last)]):
            band, *run = sources.global_arts_live("g", settings, WINDOW)
        self.assertEqual((band.title, band.start.hour, band.start.minute, band.venue, band.details, band.category),
                         ("The Band of Gold", 19, 30, "Old Hall, 1 Main St, Somerville, MA", "Songs from afar...", ""))
        self.assertEqual([(e.day.day, e.start.hour, e.category) for e in run], [(21, 20, "theater"), (22, 20, "theater"), (23, 15, "theater")])
        with patch.object(sources, "fetch", side_effect=[page]) as again:
            self.assertEqual(len(sources.global_arts_live("g", settings, WINDOW)), 4)
        self.assertEqual(again.call_count, 1)

    def test_global_arts_live_unreadable_run_and_redesign(self):
        page = self.row(2, "Leapers", "New Hall", "2027-01-21T20:00:00-05:00", "2027-01-23T15:00:00-05:00")
        with patch.object(sources, "fetch", side_effect=[page, OSError("down")]):
            self.assertEqual(len(sources.global_arts_live("g", {}, WINDOW)), 2)  # the two listed dates
        with self.assertRaises(ValueError):
            sources.parse_global_arts_live("<html>redesigned</html>")

    def test_calm_title(self):
        for before, after in (("ANA PERA ’S GARDEN", "Ana Pera’s Garden"), ("JOY : A NIGHT AT THE FAIR", "Joy: A Night at the Fair"),
                              ("ZETA: The Drummers", "ZETA: The Drummers")):
            self.assertEqual(sources.calm_title(before), after)

    def test_handel_haydn(self):
        page = """<h1 class="entry-title"><strong>SPRING&#8217;S RETURN</strong></h1><h6>Location</h6> <p>Big Hall</p>
          <h6>Dates</h6><p>Friday, March 19, 2027 at 7:30pm<br />Saturday, March 20, 2027 at 3pm<br/>Sunday, March 21, 2026 at 3:00pm</p><h6>Program</h6>"""
        found = sources.parse_handel_haydn("h", "https://h.test/concerts/26-27/spring/", page, {"venues": {"Big Hall": "Big Hall, 2 Main St"}}, WINDOW)
        self.assertEqual([(e.title, e.day.day, e.start.hour, e.start.minute, e.venue) for e in found],
                         [("Spring’s Return", 19, 19, 30, "Big Hall, 2 Main St"), ("Spring’s Return", 20, 15, 0, "Big Hall, 2 Main St")])
        self.assertEqual(sources.parse_handel_haydn("h", "u", "<h1>Choir</h1>", {}, WINDOW), [])

    def test_eventbrite_cities(self):
        def item(i, city):
            return {"id": i, "name": {"text": "Party"}, "url": "https://e.test/1?x=1", "is_free": True,
                    "start": {"utc": "2027-01-20T01:00:00Z"}, "end": {"utc": "2027-01-20T03:00:00Z"},
                    "venue": {"name": "Taproom", "address": {"address_1": "1 Main St", "city": city}}}
        data = {"events": [item("1", "Boston"), item("2", "Waltham")], "pagination": {}}
        with patch.dict("os.environ", {"EVENTBRITE_API_KEY": "k"}), patch.object(sources, "fetch_json", return_value=data):
            self.assertEqual([e.uid for e in sources.eventbrite("e", {"organizer_id": "9", "cities": ["Boston"]}, WINDOW)], ["1"])
            full = {"organizer_id": "9", "cities": ["Boston"], "rename": {"Taproom": "The Tap, 1 Main Street, Boston, MA"}}
            self.assertEqual(sources.eventbrite("e", full, WINDOW)[0].venue, "The Tap, 1 Main Street, Boston, MA")
            short = {"organizer_id": "9", "cities": ["Boston"], "rename": {"Taproom": "The Tap"}}
            self.assertEqual(sources.eventbrite("e", short, WINDOW)[0].venue, "The Tap, 1 Main St, Boston")

    def test_first_thursday_of_the_month(self):
        settings = {"title": "Quiz", "weekday": "thursday", "time": "19:00", "venue": "Pub", "url": "u", "week_of_month": 1}
        self.assertEqual([e.day for e in sources.weekly("q", settings, WINDOW)], [date(2027, 2, 4), date(2027, 3, 4), date(2027, 4, 1)])

    def test_preview_shows_local_times(self):
        show = Event("e", "1", "Talk", datetime(2027, 1, 20, 23, tzinfo=timezone.utc), "Hall", "u")
        with (patch.object(main, "full_config", return_value={"sources": {}}), patch.object(main, "load_keys"),
              patch.object(main, "collect", return_value=[SourceResult("e", [show])]), patch("builtins.print") as out):
            main.preview([])
        self.assertIn("6:00pm", out.call_args_list[0].args[0])

    AERONAUT = {"page": "https://a.test/#events", "location": "somerville", "venue": "Aeronaut Brewing Company, 14 Tyler St",
                "skip": ["closed"], "types": {"music": "music", "trivia": "trivia"}, "series": {"INDIE TRIVIA": "Indie Trivia at Aeronaut"}}

    @staticmethod
    def aeronaut_row(name, day, start="20:00", end="22:00", kind="music", **more):
        return {"name": name, "date": day, "start": start, "end": end, "category": kind, "venue_slug": "somerville",
                "description": "", "extlink": "", "tickets": "", **more}

    def test_aeronaut_calendar(self):
        row = self.aeronaut_row
        rows = [
            row("The Placeholders ", "2027-01-17", "14:30", "17:30", extlink="https://band.test/", description="Folk\n\nand &amp; more"),
            row("INDIE TRIVIA with Pat!", "2027-01-19", kind="trivia", description="Every Tuesday"),
            row("Drag Party", "2027-01-22", "21:00", "01:00", kind="ticketed", tickets="https://www.eventbrite.com/e/x-tickets-12?aff=z"),
            row("Singles Night", "2027-01-23", kind="ticketed", extlink="https://www.eventbrite.com/e/13?aff=z"),
            row("No Time Yet", "2027-01-24", "", ""),
            row("Closed for a Holiday", "2027-01-25", kind="closed"),
            row("Elsewhere", "2027-01-26", venue_slug="allston"),
            row("Last Week", "2027-01-02"),
            row("Next Winter", "2027-12-02"),
        ]
        with patch.object(sources, "fetch_json", return_value=rows):
            found = sources.aeronaut("a", {**self.AERONAUT, "url": "https://a.test/events.json"}, WINDOW)
        band, quiz, drag, singles, untimed = found
        self.assertEqual((band.title, band.start, band.end), ("The Placeholders", datetime(2027, 1, 17, 14, 30, tzinfo=TZ), datetime(2027, 1, 17, 17, 30, tzinfo=TZ)))
        self.assertEqual((band.url, band.details, band.category), ("https://a.test/#events", "Folk and & more", "music"))
        self.assertEqual((quiz.title, quiz.details, quiz.category), ("Indie Trivia at Aeronaut", "with Pat! Every Tuesday", "trivia"))
        self.assertEqual((drag.url, drag.category, drag.end), ("https://www.eventbrite.com/e/x-tickets-12", "", datetime(2027, 1, 23, 1, tzinfo=TZ)))
        self.assertEqual(singles.url, "https://www.eventbrite.com/e/13")
        self.assertFalse(untimed.timed)  # so the site hides it

    def test_aeronaut_keeps_its_id_when_the_host_or_time_changes(self):
        first, second = (sources.parse_aeronaut("a", self.AERONAUT, [self.aeronaut_row(name, "2027-01-19", start)], WINDOW)[0]
                         for name, start in (("INDIE TRIVIA with Pat!", "20:00"), ("INDIE TRIVIA with Sam!", "19:30")))
        self.assertEqual(first.key, second.key)

    def test_aeronaut_layout_change_is_an_error(self):
        for rows in ({"events": []}, [], [{"title": "Band"}], [self.aeronaut_row("X", "2027-01-19", venue_slug="allston")]):
            with self.assertRaisesRegex(ValueError, "Aeronaut"):
                sources.parse_aeronaut("a", self.AERONAUT, rows, WINDOW)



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
        with patch.object(sources, "fetch", return_value=f"<rss>{feed}</rss>"):
            found = sources.libcal("cambridge-library", settings, WINDOW)
        self.assertEqual([(e.uid, e.title, e.venue.split(",")[0]) for e in found], [
            ("1", "Horror Book Group", "Cambridge Main Library"),
            ("6", "Brewery Book Club", "Lamplighter Broadway (Central Square)"),
            ("9", "O'Neill Book Group", "O'Neill Library")])
        self.assertEqual((found[0].start, found[0].end), (datetime(2027, 1, 14, 19, tzinfo=TZ), datetime(2027, 1, 14, 20, 30, tzinfo=TZ)))
        self.assertEqual(found[0].details, "Spooky reads")
        with patch.object(sources, "fetch", return_value=item(1, "Chess Hour", kind="Games and Recreation") + item(2, "Movie", kind="Film Screening")):
            chess, movie = sources.libcal("cambridge-library", settings, WINDOW)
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
        with patch.object(sources, "fetch", side_effect=lambda url: asked.append(url) or page):
            found = sources.assabet("somerville-library", main.load_config()["sources"]["somerville-library"], WINDOW)
        self.assertEqual([u.rsplit("/", 2)[1] for u in asked], ["2027-january", "2027-february"])
        self.assertEqual([e.uid for e in found], ["games", "mixed", "sale", "west"])
        self.assertEqual((found[0].title, found[0].end), ("Board Games 'n' Snacks", datetime(2027, 1, 23, 16, 15, tzinfo=TZ)))
        self.assertEqual(found[3].venue.split(",")[0], "Somerville West Branch Library")


class GoogleShowtimesTest(unittest.TestCase):
    SOURCE = main.load_config()["sources"]["amc-assembly-row"]
    WINDOW = Window(datetime(2026, 12, 30, 12, tzinfo=timezone.utc), 270)

    def data(self, **changes):
        def film(name, *showing):
            return {"name": name, "showing": [{"time": times, "type": kind} for kind, times in showing]}
        return {"knowledge_graph": {"title": "AMC Assembly Row 12"}, "showtimes": [
            {"day": "Today", "movies": [film("Dune: Part Three", ("Standard", ["7:00pm", "12:15am"]), ("IMAX", ["7:00pm"]))]},
            {"day": "Tomorrow", "movies": [film("Werwulf", ("Dolby Cinema", ["9:30am"]))]},
            {"day": "Fri", "date": "Jan 1", "movies": [film("Werwulf", ("Standard", ["12:00pm"]))]}], **changes}

    def collect(self, *replies):
        asked = []
        def reply(url, **_):
            asked.append(url)
            return replies[len(asked) - 1]
        with patch.dict("os.environ", {"SERPAPI_API_KEY": "k"}), patch.object(sources, "fetch_json", reply):
            return sources.google_showtimes("amc", self.SOURCE, self.WINDOW), asked

    def test_times_and_formats(self):
        found, asked = self.collect(self.data())
        self.assertEqual(len(asked), 1)
        self.assertEqual([(e.title, e.start, e.details) for e in found], [
            ("Dune: Part Three", datetime(2026, 12, 30, 19, tzinfo=TZ), "Standard · IMAX"),
            ("Dune: Part Three", datetime(2026, 12, 31, 0, 15, tzinfo=TZ), "Standard"),
            ("Werwulf", datetime(2026, 12, 31, 9, 30, tzinfo=TZ), "Dolby Cinema"),
            ("Werwulf", datetime(2027, 1, 1, 12, tzinfo=TZ), "Standard")])
        self.assertEqual(len({e.key for e in found}), 4)

    def test_asks_again_then_fails(self):
        found, asked = self.collect(self.data(showtimes=[]), self.data())
        self.assertEqual((len(found), len(asked)), (4, 2))
        elsewhere = self.data(knowledge_graph={"title": "AMC Boston Common 19"})
        with self.assertRaises(ValueError):  # a failure, so saved showings stay
            self.collect(elsewhere, {"error": "Google hasn't returned any results for this query."})

    def test_needs_a_key(self):
        with patch.dict("os.environ", {"SERPAPI_API_KEY": ""}), self.assertRaises(sources.Skip):
            sources.google_showtimes("amc", self.SOURCE, self.WINDOW)

    def test_only_the_api_address_skips_robots(self):
        with patch.object(http, "robots_rules", return_value=[(False, "/")]):
            self.assertTrue(http.allowed("https://serpapi.com/search.json?q=x"))
            self.assertFalse(http.allowed("https://serpapi.com/searches/x"))
            self.assertFalse(http.allowed("https://example.com/search.json"))


class GoogleEventsTest(unittest.TestCase):
    CONFIG = main.load_config()
    SOURCE = CONFIG["sources"]["mgm-music-hall"]
    WINDOW = Window(datetime(2026, 12, 24, 17, tzinfo=timezone.utc), 270)

    @staticmethod
    def listing(title, day, clock="8:00 PM", hall="MGM Music Hall at Fenway", kind="Concert"):
        return {"title": title, "type": kind, "venue": {"name": hall},
                "date": {"start_date": day, "when": f"{day}, {clock}" if clock else day}}

    def parse(self, *listed, before=()):
        return sources.parse_google_events(self.SOURCE, list(listed), self.WINDOW.first, before)

    def test_dates_without_times(self):
        found = self.parse(
            self.listing("Gov't Mule", "Dec 31", "9:00 AM"), self.listing("FLO", "Feb 12", "11:00 PM"),
            self.listing("Dylan Scott", "Feb 7", "3:00 AM"),  # the evening of the 6th
            self.listing("The Xscape Room Tour", "Jan 23"), self.listing("Xscape Tickets", "Jan 23", None),
            self.listing("Elsewhere", "Jan 5", hall="Paradise Rock Club"), self.listing("Undated", ""),
            self.listing("MGM Music Hall Tickets", "Jan 6"), self.listing("Return to MGM Music Hall", "Jan 7"), {"title": "Nothing else"})
        self.assertEqual([(s["title"], s["day"]) for s in found], [
            ("Gov't Mule", "2026-12-31"), ("Xscape", "2027-01-23"), ("Dylan Scott", "2027-02-06"), ("FLO", "2027-02-12")])

    def test_two_acts_a_day_and_steady_names(self):
        first = self.parse(self.listing("Dar Williams", "Dec 26"), self.listing("Mama Mia Sing-Along", "Dec 26", "12:00 PM"))
        self.assertEqual([s["title"] for s in first], ["Dar Williams", "Mama Mia Sing-Along"])
        again = self.parse(self.listing("Dar Williams with Guest", "Dec 26"), before=first)
        self.assertEqual(again, first[:1])  # same uid and title, though reworded

    def test_searches_once_a_week(self):
        asked, memory = [], {}
        def reply(url, **_):
            asked.append(url)
            return {"events_results": [self.listing("Styx", "Feb 21")]}
        def go(day, **changes):
            window = Window(datetime(2027, 1, day, 17, tzinfo=timezone.utc), 270)
            return [e.title for e in sources.google_events("mgm", {**self.SOURCE, **changes, "_memory": memory}, window)]
        with patch.dict("os.environ", {"SERPAPI_API_KEY": "k"}), patch.object(sources, "fetch_json", reply):
            for day, total in ((1, 2), (2, 2), (7, 2), (8, 4), (9, 4)):
                self.assertEqual((go(day), len(asked)), (["Styx"], total))
            go(9, searches=["changed"])
            self.assertEqual(len(asked), 5)

    def test_gives_way_to_a_timed_listing(self):
        def event(source, title, start, venue="City Winery, 80 Beverly St"):
            return Event(source, title, title, start, venue, "https://x.example")
        day, night = date(2027, 1, 23), datetime(2027, 1, 23, 19, 30, tzinfo=TZ)
        config = {"sources": {"google": {"type": "google_events"}, "own": {"type": "tribe"}}}
        results = [SourceResult("google", [event("google", "The Smithereens", day), event("google", "Drag Brunch", day)]),
                   SourceResult("own", [event("own", "The Smithereens & John Wesley Harding", night)])]
        self.assertEqual(merge_duplicates(results, config), 1)
        self.assertEqual([[e.title for e in r.events] for r in results], [["Drag Brunch"], ["The Smithereens & John Wesley Harding"]])

    def test_year(self):
        for text, today, want in [("Dec 20", date(2026, 12, 24), date(2026, 12, 20)), ("Dec 1", date(2026, 12, 24), date(2027, 12, 1)),
                                  ("Dec 31", date(2027, 1, 2), date(2027, 12, 31)), ("Feb 29", date(2027, 12, 1), date(2028, 2, 29)),
                                  ("Soon", date(2027, 1, 2), None)]:
            self.assertEqual(sources.coming_date(text, today), want)

    def run_with(self, *replies):
        with patch.dict("os.environ", {"SERPAPI_API_KEY": "k"}), patch.object(sources, "fetch_json", side_effect=replies):
            return run_source("mgm-music-hall", self.CONFIG, self.WINDOW)

    def test_shown_though_untimed(self):
        result = self.run_with({"events_results": [self.listing("Styx", "Feb 21")]},
                               {"events_results": [self.listing("Styx", "Feb 21"), self.listing("Guster", "Feb 27")]})
        self.assertEqual([(e.title, e.timed, e.category) for e in result.events], [("Styx", False, "music"), ("Guster", False, "music")])
        self.assertTrue(self.run_with({"error": "no results"}, {}).error)  # a failure, so saved shows stay

    def test_needs_a_key(self):
        with patch.dict("os.environ", {"SERPAPI_API_KEY": ""}), self.assertRaises(sources.Skip):
            sources.google_events("mgm", self.SOURCE, self.WINDOW)


if __name__ == "__main__":
    unittest.main()


class EventbriteTitlesTest(unittest.TestCase):
    def test_dates_and_venues_left_out_of_titles(self):
        config = main.load_config()["sources"]
        for source, title, tidy in [
            ("carrie-nation", "February 21st, 2027- Drag Me To Bunch @ Carrie Nation", "Drag Me To Bunch"),
            ("carrie-nation", "New Year's Eve Party at Carrie Nation", "New Year's Eve Party at Carrie Nation"),
            ("mad-monkfish", "Eli Block Quintet (Monkfish Concert Series)", "Eli Block Quintet"),
        ]:
            self.assertEqual(sources.tidy_title(title, config[source]), tidy)
