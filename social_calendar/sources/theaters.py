"""Plays, musicals and ballet."""
from __future__ import annotations

import json
import re
from datetime import date, datetime

from ..collecting.fetching import fetch
from ..model import TZ, Event
from .helpers import (
    MONTHS, WEEKDAYS, Window, at, clean, clock_time, fetch_all, find_typed, ld_blocks, meta_description, money, performances,
)


def broadway_in_boston(name: str, settings: dict, window: Window) -> list[Event]:
    """Touring shows. The list gives each run's dates; the show's own page, its times."""
    page = fetch("https://boston.broadway.com/shows/")
    cards = re.findall(r'engagement-card__content-lockup">(.*?)</ul>', page, re.S)
    if not cards:
        raise ValueError("no shows found; the site may have changed")
    runs = []
    for card in cards:
        dates = clean(re.search(r'performance-dates">(.*?)</p>', card, re.S).group(1))
        link = re.search(r'<a href="([^"]+)"[^>]*>(.*?)</a>', card, re.S)
        where = clean(re.search(r"<li>(.*?)</li>", card, re.S).group(1)) if "<li>" in card else ""
        if settings.get("theaters") and where not in settings["theaters"]:
            continue
        # "Jan 12 - 24, 2027" or "Nov 27, 2026 - Jan 3, 2027"
        found = re.match(r"(\w{3}) (\d+)(?:, (\d{4}))? - (?:(\w{3}) )?(\d+), (\d{4})$", dates)
        if not found:
            raise ValueError(f"can't read dates '{dates}'")
        m1, d1, y1, m2, d2, y2 = found.groups()
        last = date(int(y2), MONTHS[(m2 or m1).lower()], int(d2))
        first = date(int(y1 or y2), MONTHS[m1.lower()], int(d1))
        if last >= window.first and first <= window.last:
            runs.append((link.group(1), clean(link.group(2)), where, first, last))
    pages = fetch_all([run[0] for run in runs])
    return [e for (url, title, where, first, last), page in zip(runs, pages)
            for e in performances(first, last, broadway_times(page, first, last), window,
                                  source=name, uid=url, title=title, venue=where, url=url, about=broadway_story(page))]


def broadway_story(page: str) -> str:
    found = re.search(r"<h2[^>]*>\s*The Story\s*</h2>(.*?)</div>", page, re.S)
    return found.group(1) if found else ""


def broadway_times(page: str, first: date, last: date) -> list[datetime]:
    """The "Upcoming Performances" cards. They give no year, so it comes from the run."""
    found = []
    for card in page.split('class="performance-card__container"')[1:]:
        day = re.search(r'performance-card__date">\s*(\w{3})\w* (\d+)', card)
        listed = re.search(r'performance-card__times">(.*?)</div>', card, re.S)
        if not day or not listed:
            continue
        month = MONTHS[day.group(1).lower()]
        when = date(first.year if month >= first.month else last.year, month, int(day.group(2)))
        found += [clock_time(when, c) for c in re.findall(r"\d{1,2}(?::\d\d)?\s*[ap]m", clean(listed.group(1)), re.I)]
    return found


def boston_ballet(name: str, settings: dict, window: Window) -> list[Event]:
    """Every performance of each production linked from the home page."""
    index = fetch("https://www.bostonballet.org/")
    links = sorted(set(re.findall(r'href="(https://www\.bostonballet\.org/performances/[a-z0-9-]+/)"', index)))
    events, seen = [], set()
    for link, page in zip(links, fetch_all(links)):
        found = parse_ballet(page, window)
        if not found or found[0] in seen:
            continue  # tours, student nights and extra pages about a production
        title, first, last, stamps = found
        seen.add(title)
        about = next((d["description"] for d in find_typed(ld_blocks(page), {"EventSeries", "DanceEvent"}) if d.get("description")), "")
        events += performances(first, last, stamps, window, source=name, uid=title, title=f"Boston Ballet: {title}",
                               venue="Citizens Opera House, 539 Washington St, Boston, MA", url=link, about=about)
    if not events and links:
        raise ValueError("no productions found; the site may have changed")
    return events


def parse_ballet(page: str, window: Window) -> tuple | None:
    """(title, first day, last day, performances). Pages carry some of: the run,
    each performance as data, and a written PERFORMANCE CALENDAR."""
    blocks = ld_blocks(page)
    # Its times say +0000 but are Boston times.
    dances = [d for d in find_typed(blocks, {"DanceEvent"}) if d.get("startDate")]
    stamps = [datetime.fromisoformat(d["startDate"][:16]) for d in dances if len(d["startDate"]) >= 16]
    if not stamps:
        stamps = ballet_calendar(page, window)
    series = next(iter(find_typed(blocks, {"EventSeries"})), None)
    if series:
        first = date.fromisoformat(series["startDate"][:10])
        last = date.fromisoformat((series.get("endDate") or series["startDate"])[:10])
        return clean(series["name"]), first, last, stamps
    if not stamps:
        return None
    heading = re.search(r'<meta property="og:title" content="([^"]*)"', page)
    title = dances[0]["name"].split(": ")[0] if dances else heading.group(1).split(" | ")[0] if heading else ""
    return (clean(title), min(stamps).date(), max(stamps).date(), stamps) if title else None


def ballet_calendar(page: str, window: Window) -> list[datetime]:
    """"Saturday, May 22, 1:30 pm and 7:30 pm". The weekday tells which year."""
    found = []
    text = clean(page.partition("PERFORMANCE CALENDAR")[2])
    clock = r"\d{1,2}(?::\d\d)? ?[ap]m"
    for weekday, month, day, clocks in re.findall(rf"([A-Z][a-z]+day), ([A-Z][a-z]+) (\d+), ({clock}(?:(?:,| and|, and| &) {clock})*)", text):
        number = MONTHS.get(month[:3].lower())
        for year in (window.first.year, window.first.year + 1, window.first.year - 1):
            try:
                when = date(year, number, int(day))
            except (TypeError, ValueError):
                continue
            if WEEKDAYS[when.weekday()] == weekday.lower():
                found += [clock_time(when, c) for c in re.findall(clock, clocks)]
                break
    return found


# ------------------------------------------------------------------ BosTix
# ArtsBoston's calendar, where theaters post their own shows. Its lists come a
# few at a time, with the rest from the address on their "show more" button.

BOSTIX_MORE = r'data-sourcedata="(https://bostix\.org/wp-admin/admin-ajax\.php\?action=%s[^"]*)"'

BOSTIX_DATES = 30     # the most performances an event's own page gives...

BOSTIX_PER_PAGE = 5   # ...and how many each "load more" page has


def bostix(name: str, settings: dict, window: Window) -> list[Event]:
    """Every performance of the shows on a venue's BosTix page."""
    shows = bostix_shows(settings["page"], window)
    return [e for url, title, first, last, page in shows
            for e in performances(first, last, bostix_times(page), window, source=name, uid=url,
                                  title=title, venue=settings["venue"], url=url, about=bostix_about(page))]


def bostix_about(page: str) -> str:
    return next((e["description"] for e in find_typed(ld_blocks(page), {"Event"}) if e.get("description")), "")


def bostix_shows(listing: str, window: Window) -> list[tuple]:
    """(address, title, first day, last day, its page) for a venue's or company's upcoming shows."""
    page = fetch(listing)
    if 'data-target="1"' not in page:
        raise ValueError("BosTix's list of upcoming events wasn't found; the site may have changed")
    part = page.partition('data-target="1"')[2].partition('data-target="2"')[0]
    more = re.search(BOSTIX_MORE % "apollo_show_more_upcoming_", part)
    link = more.group(1).replace("&amp;", "&") if more else ""  # unescape() would read "&curren" as a sign
    for number in range(2, 12):
        if not link:
            break
        reply = json.loads(fetch(re.sub(r"\bpage=\d+", f"page={number}", link)))
        part += reply.get("html") or ""
        if not reply.get("have_more"):
            break
    shows = {}
    for item in part.split('class="more-frm-itm"')[1:]:
        link_title = re.search(r'<h3>\s*<a href="([^"]+)"[^>]*>(.*?)</a>', item, re.S)
        dates = re.search(r'class="p-date">(.*?)</p>', item, re.S)
        run = bostix_run(clean(dates.group(1))) if dates else None
        if link_title and run and run[1] >= window.first and run[0] <= window.last:
            shows[link_title.group(1)] = (clean(link_title.group(2)), *run)
    return [(url, *show, page) for (url, show), page in zip(shows.items(), fetch_all(list(shows)))]


def bostix_run(text: str) -> tuple[date, date] | None:
    """"Jan 29, 2027", "Jan 22 - Jan 24, 2027" or "Dec 21, 2026 - Jan 3, 2027"."""
    found = re.match(r"(\w{3})\w* (\d+)(?:, (\d{4}))?(?: [-–] (\w{3})\w* (\d+), (\d{4}))?$", text)
    if not found or not (found.group(3) or found.group(6)):
        return None
    m1, d1, y1, m2, d2, y2 = found.groups()
    first = date(int(y1 or y2), MONTHS[m1.lower()], int(d1))
    return first, date(int(y2), MONTHS[m2.lower()], int(d2)) if m2 else first


def bostix_times(page: str) -> list[datetime]:
    stamps = [datetime.strptime(s, "%Y%m%dT%H%M%S") for s in re.findall(r'<option value="(\d{8}T\d{6})/', page)]
    more = re.search(BOSTIX_MORE % "apollo_get_more_offer_dates_times", page)
    if more and len(stamps) >= BOSTIX_DATES:  # a long run: read on from where the page stopped
        for number in range(BOSTIX_DATES // BOSTIX_PER_PAGE + 1, 40):
            reply = json.loads(fetch(re.sub(r"\bpage=\d+", f"page={number}", more.group(1).replace("&amp;", "&"))))
            for day, clock in re.findall(r'l-dt-tt">\s*\w+, (\w+ \d+, \d{4})\s*</div>.*?<p>\s*(\d{1,2}:\d\d [ap]m)', reply.get("html") or "", re.S):
                stamps.append(clock_time(datetime.strptime(day, "%b %d, %Y").date(), clock))
            if not reply.get("have_more"):
                break
    return stamps


def huntington(name: str, settings: dict, window: Window) -> list[Event]:
    """Huntington Theatre productions from the public Plays and Events page.

    Its performance times are under /admin/, which robots.txt disallows, so they
    come from the listings it posts on BosTix. Where the two disagree on a run's
    dates, its own page wins and the run is one multi-day entry.
    Digital streams are skipped: not in person.
    """
    page = fetch(settings.get("url", "https://www.huntingtontheatre.org/plays-and-events/"))
    runs = parse_huntington(name, page, window)
    if not settings.get("bostix"):
        return runs
    posted, abouts = {}, {}
    for *_, theirs in bostix_shows(settings["bostix"], window):
        site = re.search(r'data-activity="click-official-website"[^>]*>\s*([^<\s]+)', theirs)
        if site:
            # Weekday mornings are matinees for school groups.
            abouts[site.group(1).rstrip("/")] = bostix_about(theirs)
            posted[site.group(1).rstrip("/")] = [t for t in bostix_times(theirs) if t.hour >= 12 or t.weekday() >= 5]
    return [e for run in runs
            for e in performances(run.start, run.last_day, posted.get(run.url.rstrip("/"), []), window,
                                  source=name, uid=run.uid, title=run.title, venue=run.venue, url=run.url,
                                  about=abouts.get(run.url.rstrip("/"), ""))]


def parse_huntington(name: str, page: str, window: Window) -> list[Event]:
    cards = re.findall(r'<div class="c-event-card c-col">(.*?)(?=<div class="c-event-card c-col">|</section>|$)', page, re.S)
    if not cards:
        raise ValueError("no shows found; the site may have changed")
    events, seen = [], set()
    for card in cards:
        link = re.search(r'c-event-card__link"[^>]*href="([^"]+)"', card)
        title = re.search(r'<h3 class="c-col-title">(.*?)</h3>', card, re.S)
        dates = re.search(r'c-event-card__date">(.*?)</p>', card, re.S)
        where = re.search(r'c-event-card__venue">(.*?)</p>', card, re.S)
        if not (link and title and dates and where) or link.group(1) in seen:
            continue
        seen.add(link.group(1))
        dates, where = clean(dates.group(1)), clean(where.group(1))
        # "February 18 - March 21, 2027", "March 4 - 7, 2027", "Nov 24 – Dec 13, 2026", "May 17, 2027"
        found = re.match(r"([A-Za-z]+)\.? (\d+)(?:, (\d{4}))?(?:\s*[-–]\s*(?:([A-Za-z]+)\.? )?(\d+))?, (\d{4})$", dates)
        if not found or found.group(1)[:3].lower() not in MONTHS:
            continue  # "Digital Stream" cards and other non-dated items
        m1, d1, y1, m2, d2, y2 = found.groups()
        first = date(int(y1 or y2), MONTHS[m1[:3].lower()], int(d1))
        last = date(int(y2), MONTHS[(m2 or m1)[:3].lower()], int(d2 or d1))
        if last < window.first:
            continue
        events.append(Event(
            source=name, uid=link.group(1), title=clean(title.group(1)),
            start=first, end=last if last != first else None,
            venue=f"{where.rstrip('.')}, Boston, MA", url=link.group(1),
            details=f"Runs {dates}" if last != first else "",
        ))
    return events


def boch_center(name: str, settings: dict, window: Window) -> list[Event]:
    """Boch Center (Wang, Shubert, Cutler Majestic): the list of shows, then each
    show's page for its showtimes and starting price."""
    page = fetch("https://www.bochcenter.org/events/all")
    shows = parse_boch_list(page)
    pages = fetch_all([url for url, _, _ in shows], tolerant=True)
    events = []
    for (url, title, hall), detail in zip(shows, pages):
        if not detail:
            continue
        events.extend(parse_boch_show(name, url, title, hall, detail, window))
    return events


def parse_boch_list(page: str) -> list[tuple[str, str, str]]:
    shows = []
    for block in re.split(r'<div class="eventItem entry', page)[1:]:
        if "data.full_url" in block[:3000]:  # the search box's template, not a show
            continue
        link = re.search(r'<h3 class="title[^"]*">\s*<a href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        hall = re.search(r'class="[^"]*location[^"]*">(.*?)</', block, re.S)
        if link and "parking" not in block[:200]:
            shows.append((link.group(1), clean(link.group(2)), clean(hall.group(1)) if hall else ""))
    return list(dict.fromkeys(shows))


def parse_boch_show(name, url, title, hall, page, window) -> list[Event]:
    hall = hall or (clean(m.group(1)) if (m := re.search(r'<div class="label">Venue</div>\s*<span>(.*?)</span>', page, re.S)) else "")
    prices = re.search(r'<div class="label">Ticket Prices</div>\s*<span>(.*?)</span>', page, re.S)
    price = money(clean(prices.group(1))) if prices else None
    about = re.search(r'<div class="event_description[^>]*>(.*?)</div>', page, re.S)
    events = []
    for m in re.finditer(r'<div id="showing_(\d+)"(.*?)<span class="time">\s*(.*?)\s*</span>', page, re.S):
        parts = {k: clean(v) for k, v in re.findall(r'class="m-date__(month|day|year)">(.*?)</span>', m.group(2))}
        try:
            day = datetime.strptime(f"{parts['month']} {parts['day']} {parts['year'].strip(', ')}", "%b %d %Y").date()
        except (KeyError, ValueError):
            continue
        try:
            clock = datetime.strptime(m.group(3).upper().replace(" ", ""), "%I:%M%p").strftime("%H:%M")
        except ValueError:
            continue  # "TBA"
        start = at(day, clock)
        if not window.has(day):
            continue
        events.append(Event(
            source=name, uid=m.group(1), title=title, start=start,
            venue=f"{hall}, Boston, MA" if hall else "Boch Center, 270 Tremont St, Boston, MA",
            url=url, price=price,
            details=f"From ${price:g}" if price is not None else "", about=about.group(1) if about else "",
        ))
    return events


ART_HALLS = {
    "Goel Center": "Goel Center for Creativity & Performance, 175 N Harvard St, Boston, MA",
    "Loeb": "Loeb Drama Center, 64 Brattle St, Cambridge, MA",
}


def american_rep(name: str, settings: dict, window: Window) -> list[Event]:
    """American Repertory Theater: one calendar page with every performance, and
    each production's page for which of its two theaters it's in."""
    shows = parse_art(fetch("https://americanrepertorytheater.org/calendar"), window)
    pages = {slug: f"https://americanrepertorytheater.org/shows-events/{slug}/" for slug in dict.fromkeys(s[0] for s in shows)}
    read = dict(zip(pages, fetch_all(list(pages.values()))))
    halls = {slug: art_hall(page) for slug, page in read.items()}
    abouts = {slug: meta_description(page) for slug, page in read.items()}
    return [Event(source=name, uid=uid, title=title, start=start, venue=halls[slug], url=pages[slug], about=abouts[slug])
            for slug, title, uid, start in shows]


def parse_art(page: str, window: Window) -> list[tuple]:
    found = page.find('"calendarInstances":')
    if found < 0:
        raise ValueError("A.R.T.'s calendar wasn't found in the page; the site may have changed")
    items, _ = json.JSONDecoder().raw_decode(page[found + len('"calendarInstances":'):].lstrip())
    shows = []
    for item in items:
        show = item.get("parent") or {}
        # Drafts and placeholders ("Special Events 2040") aren't shows.
        if show.get("post_status") != "publish" or show.get("post_name", "").startswith("special-events"):
            continue
        start = datetime.fromisoformat(item["post_date"]).replace(tzinfo=TZ)
        if window.has(start.date()):
            shows.append((show["post_name"], clean(show["post_title"]), str(item["ID"]), start))
    return shows


def art_hall(page: str) -> str:
    # The production's own hall comes right after "see showtimes"; the footer
    # mentions the Loeb on every page.
    text = clean(re.sub(r"(?s)<(script|style).*?</\1>", " ", page))
    after = text.lower().find("see showtimes")
    near = text[after:after + 200] if after >= 0 else ""
    return next((address for hall, address in ART_HALLS.items() if hall in near), ART_HALLS["Loeb"])


def lyric_stage(name: str, settings: dict, window: Window) -> list[Event]:
    """Lyric Stage: the home page links each production's ticket page, which
    lists every performance."""
    home = fetch("https://www.lyricstage.com/")
    ids = list(dict.fromkeys(re.findall(r"/buy-tickets/?\?id=(\d+)", home)))
    if not ids:
        raise ValueError("no ticket pages linked from Lyric Stage's home page; the site may have changed")
    urls = [f"https://www.lyricstage.com/buy-tickets?id={i}" for i in ids]
    return [e for i, url, page in zip(ids, urls, fetch_all(urls)) for e in parse_lyric(name, i, url, page, window)]


def parse_lyric(name: str, show_id: str, url: str, page: str, window: Window) -> list[Event]:
    title = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S)
    if not title:
        return []
    tagline = re.search(r"</h1>\s*<p[^>]*>(.*?)</p>", page, re.S)
    events = []
    for block in re.split(r"<h3", page)[1:]:
        head, _, rest = block.partition("</h3>")
        day = re.search(r"\w+day, (\w+ \d{1,2}, \d{4})", clean("<h3" + head))
        if not day:
            continue
        when = datetime.strptime(day.group(1), "%B %d, %Y").date()
        if not window.has(when):
            continue
        for clock in re.findall(r"<p[^>]*>\s*(\d{1,2}:\d\d\s*[ap]m)\s*</p>", rest, re.I):
            start = at(when, datetime.strptime(clock.upper().replace(" ", ""), "%I:%M%p").strftime("%H:%M"))
            events.append(Event(
                source=name, uid=f"{show_id}|{start.isoformat()}", title=clean(title.group(1)), start=start,
                venue="Lyric Stage, 140 Clarendon St, Boston, MA", url=url, about=tagline.group(1) if tagline else "",
            ))
    return events


def central_square(name: str, settings: dict, window: Window) -> list[Event]:
    """Central Square Theater: each show's "Buy Tickets" page lists every performance."""
    index = fetch("https://www.centralsquaretheater.org/shows-events/")
    slugs = sorted(set(re.findall(r'href="https?://www\.centralsquaretheater\.org/calendar/buy-tickets-to-([a-z0-9-]+)/"', index)))
    if not slugs:
        raise ValueError("no shows on sale; the site may have changed")
    urls = [f"https://www.centralsquaretheater.org/calendar/buy-tickets-to-{slug}/" for slug in slugs]
    return [e for url, page in zip(urls, fetch_all(urls)) for e in parse_central_square(name, settings, url, page, window)]


def parse_central_square(name: str, settings: dict, url: str, page: str, window: Window) -> list[Event]:
    listed = find_typed(ld_blocks(page), {"Event"})
    if not listed:
        raise ValueError(f"no performances found on {url}")
    events = []
    for item in listed:
        if str(item.get("eventStatus", "")).endswith(("EventCancelled", "EventPostponed")):
            continue
        # "2027-4-1T19:30-5:00": Boston time. The offset is wrong in summer, so it's left out.
        start = datetime(*map(int, re.match(r"(\d+)-(\d+)-(\d+)T(\d+):(\d+)", item["startDate"]).groups()), tzinfo=TZ)
        if not window.has(start.date()):
            continue
        title = clean(item["name"])
        plain = re.sub(r"\s*\(captioned\)$", "", title, flags=re.I)
        events.append(Event(
            source=name, uid=item["@id"], title=plain, start=start, venue=settings["venue"], url=url,
            details="Captioned" if plain != title else "",
        ))
    return events
