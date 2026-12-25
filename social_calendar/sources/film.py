"""Movie theaters. (Those only Google lists are in google.py.)"""
from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta
from urllib.parse import urlencode, urlsplit

from ..collecting.fetching import allowed as http_allowed, fetch, fetch_json
from ..model import TZ, Event
from .helpers import (
    Window, at, calm_title, clean, fetch_all, find_typed, ld_blocks, meta_description, money, parse_time,
)


def coolidge(name: str, settings: dict, window: Window) -> list[Event]:
    """Coolidge Corner Theatre. robots.txt rules out the dated showtimes pages
    (/showtimes?date=...), so: film links from the listing pages, then each
    film's own page, which lists all its showtimes."""
    listings = fetch_all(["https://coolidge.org/showtimes", "https://coolidge.org/films-events/now-playing",
                          "https://coolidge.org/films-events/coming-soon"], tolerant=True)
    films = list(dict.fromkeys(m for page in listings for m in re.findall(r'class="film-card__link" title="[^"]*" href="(/films/[^"]+)"', page)))
    if not films:
        raise ValueError("no films found on the listing pages")
    events = []
    for path, page in zip(films, fetch_all([f"https://coolidge.org{p}" for p in films], tolerant=True)):
        events.extend(parse_coolidge_film(name, path, page, window))
    return events


def parse_coolidge_film(name: str, path: str, page: str, window: Window) -> list[Event]:
    title = re.search(r'<h1[^>]*>(.*?)</h1>', page, re.S)
    title = clean(title.group(1)) if title else path.rsplit("/", 1)[-1].replace("-", " ").title()
    listing = page.split('class="film-showtime-list"', 1)
    if len(listing) < 2:
        return []
    program = [clean(x) for x in re.findall(r'<span class="film-program__title">(.*?)</span>', page.split('class="node__content"')[0], re.S)]
    about = meta_description(page)
    events, day = [], None
    for m in re.finditer(r'<span class="datepicker__date">(\d+)/(\d+)</span>|<span class="showtime-ticket__time">\s*([\d:]+\s*[ap]m)\s*</span>',
                         listing[1].split("</section>")[0], re.I):
        if m.group(1):
            month, dom = int(m.group(1)), int(m.group(2))
            year = window.first.year + (1 if month < window.first.month - 1 else 0)  # December -> January wraps
            day = date(year, month, dom)
            continue
        if not day or not window.has(day):
            continue
        start = at(day, datetime.strptime(m.group(3).replace(" ", "").upper(), "%I:%M%p").strftime("%H:%M"))
        events.append(Event(
            source=name, uid=f"{path}|{start.isoformat()}", title=title, start=start,
            venue="Coolidge Corner Theatre, 290 Harvard St, Brookline, MA",
            url="https://coolidge.org" + path, details=" · ".join(dict.fromkeys(program)), about=about,
        ))
    return events


def wp_theatre(name: str, settings: dict, window: Window) -> list[Event]:
    """Sites using WordPress's "Theater" plugin (Somerville Theatre, Capitol).

    Its feed lists every show with a date to come, but without times; each
    show's own page has them. Settings: url = the site, venue. Films are always
    "film"; anything else follows the source's category and classify settings.
    """
    feed = fetch(settings["url"].rstrip("/") + "/upcoming_events")
    shows = list(dict.fromkeys(html.unescape(u.strip()) for u in re.findall(r"<item>.*?<link>(.*?)</link>", feed, re.S)))
    if not shows:
        raise ValueError("no shows in the upcoming events feed")
    # Not tolerant: a page that fails must not make its shows look cancelled.
    return [e for url, page in zip(shows, fetch_all(shows)) for e in parse_wp_theatre(name, settings, url, page, window)]


def parse_wp_theatre(name: str, settings: dict, url: str, page: str, window: Window) -> list[Event]:
    dates = [e for e in find_typed(ld_blocks(page), {"Event"}) if e.get("startDate")]
    if not dates:
        raise ValueError(f"no dates found on {url}")
    article = re.search(r'<article[^>]* class="([^"]*)"', page)
    film = bool(article and re.search(r"\bcategory-movies?\b", article.group(1)))
    minutes = re.search(r"Duration: (\d+)", page)
    blurb = re.search(r'class="production-synopis">(.*?)<!-- \.entry-content', page, re.S)
    about = blurb.group(1) if blurb else ""
    blurb = clean(about)

    # The structured dates have the year; the ticket list beside them has the
    # format or captions, the room, and whether it's sold out or cancelled.
    listed = {}
    tickets = page.split("wpt_context_production_events", 1)[-1].split("</main>")[0]
    for block in tickets.split('<div class="wp_theatre_event">')[1:]:
        def part(kind):
            found = re.search(rf'<div class="[^"]*\bwp_theatre_event_{kind}">(.*?)</div>', block, re.S)
            return clean(found.group(1)) if found else ""
        status = re.search(r"tickets_status_(\w+)", block)
        # A film can start in two rooms at once.
        listed.setdefault((part("startdate"), part("starttime").lower()), []).append(
            (part("remark"), part("venue"), status.group(1) if status else ""))

    events = {}
    for item in dates:
        start = parse_time(item["startDate"])
        if not isinstance(start, datetime) or not window.has(start.date()):
            continue
        rooms = listed.get((f"{start:%A %B} {start.day}", f"{start:%I:%M %p}".lstrip("0").lower()), [])
        running = [r for r in rooms if r[2] != "cancelled"]
        if rooms and not running:
            continue
        notes = [remark for remark, _, _ in running] + [room for _, room, _ in running]
        if running and all(status == "soldout" for _, _, status in running):
            notes.append("Sold out")
        if not film:
            notes.append(blurb[:300])
        events[start] = Event(
            source=name, uid=f"{urlsplit(url).path}|{item['startDate']}", title=calm_title(clean(item["name"])), start=start,
            end=start + timedelta(minutes=int(minutes.group(1))) if minutes and int(minutes.group(1)) else None,
            venue=settings["venue"], url=url, details=" · ".join(dict.fromkeys(n for n in notes if n)),
            text="" if film else blurb, category="film" if film else "", about=about,
        )
    return list(events.values())


def harvard_film_archive(name: str, settings: dict, window: Window) -> list[Event]:
    events, url = [], "https://harvardfilmarchive.org/calendar"
    for _ in range(4):
        page = fetch(url)
        events.extend(parse_hfa(name, page, window))
        more = re.search(r'href="(/calendar\?page=\d+)"[^>]*>\s*(?:Next|›|&rsaquo;|»)', page) or \
            re.search(rf'href="(/calendar\?page={_ + 2})"', page)
        if not more or not http_allowed("https://harvardfilmarchive.org" + more.group(1)):
            break
        url = "https://harvardfilmarchive.org" + more.group(1)
    return list({e.uid: e for e in events}.values())


def parse_hfa(name: str, page: str, window: Window) -> list[Event]:
    events = []
    for block in page.split('m-calendar__spot--event event')[1:]:
        link = re.search(r'href="(/calendar/[^"]+)"', block)
        when = re.search(r'<time datetime="(\d{4}-\d\d-\d\d \d\d:\d\d):\d\d">', block)
        title = re.search(r'<h5 class="event__title">(.*?)</h5>', block, re.S)
        if not (link and when and title):
            continue
        start = datetime.strptime(when.group(1), "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
        if not window.has(start.date()):
            continue
        series = re.search(r'<div class="event__series">(.*?)</div>', block, re.S)
        info = re.search(r'<div class="event__info">(.*?)</div>', block, re.S)
        labels = [clean(x) for x in re.findall(r'<span class="tooltip">(.*?)</span>', block)]
        events.append(Event(
            source=name, uid=link.group(1), title=clean(title.group(1)), start=start,
            venue="Harvard Film Archive, 24 Quincy St, Cambridge, MA",
            url="https://harvardfilmarchive.org" + link.group(1),
            details=" · ".join(x for x in [clean(info.group(1)) if info else "", *labels] if x),
            text=clean(series.group(1)) if series else "",
        ))
    return events


def ticketure(name: str, settings: dict, window: Window) -> list[Event]:
    """One category of a Ticketure ticket site (the Museum of Science), through
    the request its own events page makes: films, prices and every showing."""
    query = urlencode({"category._in": settings["ticket_category"], "hidden_type._in": "public_browsable",
                       "_embed": "ticket_group,ticket_type,event_session"})
    return parse_ticketure(name, settings, fetch_json(f"{settings['site']}/cached_api/events/available?{query}"), window)


def parse_ticketure(name: str, settings: dict, data: dict, window: Window) -> list[Event]:
    shows = {s["id"]: s for s in data["event_template"]["_data"] if s["category"] == settings["ticket_category"]}
    show_of = {g["id"]: g["event_template_id"] for g in data["ticket_group"]["_data"]} if shows else {}
    prices: dict[str, float] = {}  # the full price: the dearest ticket, not a discount
    for ticket in data["ticket_type"]["_data"] if shows else []:
        show, amount = show_of.get(ticket["ticket_group_id"]), money(f"${ticket['currency_amount']}")
        if show and amount is not None:
            prices[show] = max(amount, prices.get(show, 0))
    events = []
    for showing in data["event_session"]["_data"] if shows else []:
        show, start = shows.get(showing["event_template_id"]), parse_time(showing["start_datetime"])
        if not show or not window.has(start.date()):
            continue
        price = prices.get(show["id"])
        events.append(Event(
            source=name, uid=showing["id"], title=clean(show["name"]), start=start,
            end=parse_time(showing["end_datetime"]) if showing.get("end_datetime") else None,
            venue=settings["venue"], url=f"{settings['site']}/events/{show['id']}", price=price,
            details=" · ".join(n for n in (f"${price:g}" if price else "", "Sold out" if showing.get("sold_out") else "") if n),
            about=show.get("description") or "",
        ))
    return events
