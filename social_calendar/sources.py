"""One function per kind of source. Each returns a list of Events or raises.

To support a new kind of site, write a function taking (name, settings, window)
and add it to SOURCE_TYPES.
"""
from __future__ import annotations

import html
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from urllib.parse import urlencode

from .http import fetch, fetch_json
from .model import TZ, Event


class Skip(Exception):
    """The source can't run yet (e.g. missing key). Its events are left alone."""


@dataclass
class Window:
    now: datetime
    days: int

    @property
    def first(self) -> date:
        return self.now.astimezone(TZ).date()

    @property
    def last(self) -> date:
        return self.first + timedelta(days=self.days)

    def has(self, day: date) -> bool:
        return self.first <= day <= self.last


def clean(markup: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", markup))).strip()


def parse_time(value: str) -> datetime | date:
    """ISO text to a local datetime, or a date when there is no time in it."""
    if len(value) == 10:
        return date.fromisoformat(value)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.astimezone(TZ) if parsed.tzinfo else parsed.replace(tzinfo=TZ)


def fetch_all(urls: list[str]) -> list[str]:
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(fetch, urls))


# ------------------------------------------------------------------- Sports


def mlb(name: str, settings: dict, window: Window) -> list[Event]:
    team = settings["team_id"]
    query = urlencode(
        {"sportId": 1, "teamId": team, "startDate": window.first, "endDate": window.last}
    )
    data = fetch_json(f"https://statsapi.mlb.com/api/v1/schedule?{query}")
    events = []
    for game in (g for day in data["dates"] for g in day["games"]):
        venue = game["venue"]["name"]
        if game["teams"]["home"]["team"]["id"] != team or venue != settings["home_venue"]:
            continue
        # A postponed game stays listed on its old date alongside the new one.
        if game["status"]["detailedState"] in ("Postponed", "Cancelled"):
            continue
        tbd = game["status"].get("startTimeTBD")
        home, away = (game["teams"][side]["team"]["name"] for side in ("home", "away"))
        events.append(
            Event(
                source=name,
                uid=str(game["gamePk"]),
                title=f"{home} vs. {away}",
                start=parse_time(game["officialDate"] if tbd else game["gameDate"]),
                venue=venue,
                url=f"https://www.mlb.com/gameday/{game['gamePk']}",
            )
        )
    return events


def nhl(name: str, settings: dict, window: Window) -> list[Event]:
    team = settings["team"]
    data = fetch_json(f"https://api-web.nhle.com/v1/club-schedule-season/{team}/now")
    events = []
    for game in data["games"]:
        if game["homeTeam"]["abbrev"] != team or game.get("neutralSite"):
            continue
        if game.get("gameScheduleState", "OK") in ("PPD", "CNCL"):
            continue
        tbd = game.get("gameScheduleState") == "TBD"
        home, away = (
            f"{t['placeName']['default']} {t['commonName']['default']}"
            for t in (game["homeTeam"], game["awayTeam"])
        )
        events.append(
            Event(
                source=name,
                uid=str(game["id"]),
                title=f"{home} vs. {away}" + (" (preseason)" if game["gameType"] == 1 else ""),
                start=parse_time(game["gameDate"] if tbd else game["startTimeUTC"]),
                venue=game["venue"]["default"],
                url=f"https://www.nhl.com/gamecenter/{game['id']}",
            )
        )
    return events


# ------------------------------------------------------------------- Venues


def goofs(name: str, settings: dict, window: Window) -> list[Event]:
    """Show links are /p/show/YYYY-MM-DD-HHMM; the page title has the name."""
    sitemap = fetch("https://goofscomedy.com/sitemap.xml")
    shows = {}
    for url, stamp in re.findall(
        r"<loc>(https://goofscomedy\.com/p/show/(\d{4}-\d\d-\d\d-\d{4})[^<]*)</loc>", sitemap
    ):
        start = datetime.strptime(stamp, "%Y-%m-%d-%H%M").replace(tzinfo=TZ)
        if window.has(start.date()):
            shows[url] = start
    events = []
    for (url, start), page in zip(shows.items(), fetch_all(list(shows))):
        found = re.search(r"<title>(.*?)</title>", page, re.S)
        if not found:
            raise ValueError(f"no title on {url}")
        # "Name - Dec 18, 2026 | Goofs Comedy Club"
        title = re.sub(r" - \w{3} \d{1,2}, \d{4} \|.*$", "", clean(found.group(1)))
        events.append(
            Event(
                source=name,
                uid=url.rsplit("/", 1)[1],
                title=title,
                start=start,
                venue="Goofs Comedy Club, 432 McGrath Hwy, Somerville, MA",
                url=url,
            )
        )
    return events


def wilbur(name: str, settings: dict, window: Window) -> list[Event]:
    """Month grids list the events; each event page has its exact show times."""
    base = settings["url"]
    months, month = [], window.first.replace(day=1)
    while month <= window.last:
        months.append(f"{base}/calendar/?mo={month.month}&yr={month.year}")
        month = (month + timedelta(days=32)).replace(day=1)
    links = set()
    for page in fetch_all(months):
        if "calendar-table" not in page:
            raise ValueError("calendar grid not found; the site may have changed")
        # A list below the grid repeats the events without dates; skip those.
        for tag in re.findall(r'<a class="event-title"[^>]*>', page):
            url = re.search(r'href="([^"]+)"', tag)
            day = re.search(r'data-date="([^"]+)"', tag)
            if url and day and window.has(date.fromisoformat(day.group(1))):
                links.add(url.group(1))
    urls = sorted(links)
    events = []
    for url, page in zip(urls, fetch_all(urls)):
        heading = re.search(r'class="event-page".*?<h2>(.*?)</h2>', page, re.S)
        rows = re.findall(r'<li class="event-ticket-row.*?</li>', page, re.S)
        if not heading or not rows:
            raise ValueError(f"show times not found on {url}")
        body = re.search(r'class="event-description-body">(.*?)</section>', page, re.S)
        slug = url.rstrip("/").rsplit("/", 1)[1]
        for row in rows:
            stamps = re.findall(r'<time datetime="([^"]+)"', row)
            if not stamps:
                raise ValueError(f"show times not found on {url}")
            stamp = max(stamps, key=len)  # prefer the one with a time
            events.append(
                Event(
                    source=name,
                    uid=f"{slug}|{stamp}",
                    title=clean(heading.group(1)),
                    start=parse_time(stamp),
                    venue=settings["venue"],
                    url=url,
                    details="Sold out" if "sold-out" in row else "",
                    text=clean(body.group(1)) if body else "",
                )
            )
    return events


def jsonld(name: str, settings: dict, window: Window) -> list[Event]:
    """Any page that embeds schema.org Event data."""
    return parse_jsonld(name, settings, fetch(settings["url"]))


def parse_jsonld(name: str, settings: dict, page: str) -> list[Event]:
    events = []

    def visit(node):
        if isinstance(node, list):
            for item in node:
                visit(item)
        elif isinstance(node, dict):
            kinds = node.get("@type", "")
            kinds = kinds if isinstance(kinds, list) else [kinds]
            if any(k.endswith("Event") for k in kinds) and node.get("startDate"):
                add(node)
            else:
                for value in node.values():
                    visit(value)

    def add(node):
        status = str(node.get("eventStatus", ""))
        if status.endswith(("EventCancelled", "EventPostponed")):
            return
        place = node.get("location") or {}
        place = place[0] if isinstance(place, list) else place
        address = place.get("address", "") if isinstance(place, dict) else ""
        if isinstance(address, dict):
            parts = ("streetAddress", "addressLocality", "addressRegion")
            address = ", ".join(address[p] for p in parts if address.get(p))
        offers = node.get("offers") or {}
        offers = offers[0] if isinstance(offers, list) and offers else offers
        price = offers.get("price") if isinstance(offers, dict) else None
        end = parse_time(node["endDate"]) if node.get("endDate") else None
        url = node.get("url") or settings["url"]
        events.append(
            Event(
                source=name,
                uid=f"{node.get('@id') or url}|{node['startDate']}",
                title=clean(node["name"]),
                start=parse_time(node["startDate"]),
                end=end if isinstance(end, datetime) else None,
                venue=", ".join(p for p in (settings["venue"], address) if p),
                url=url,
                details=f"From ${price}" if price else "",
                text=clean(node.get("description") or ""),
            )
        )

    for block in ld_blocks(page):
        visit(block)
    return events


def ticketmaster(name: str, settings: dict, window: Window) -> list[Event]:
    key = os.environ.get("TICKETMASTER_API_KEY")
    if not key:
        raise Skip("no Ticketmaster key yet")
    api = "https://app.ticketmaster.com/discovery/v2"

    def norm(text):
        return re.sub(r"[^a-z0-9]", "", text.lower())

    ids = list(settings.get("venue_ids", []))
    if not ids:
        wanted = {norm(v) for v in settings["venue_names"]}
        for venue_name in settings["venue_names"]:
            query = urlencode(
                {"apikey": key, "keyword": venue_name, "stateCode": "MA", "countryCode": "US", "size": 50}
            )
            found = fetch_json(f"{api}/venues.json?{query}").get("_embedded", {}).get("venues", [])
            for venue in found:
                city = venue.get("city", {}).get("name", "")
                if norm(venue.get("name", "")) in wanted and settings.get("city", city) == city:
                    ids.append(venue["id"])
        ids = sorted(set(ids))
        if not ids:
            raise ValueError("Ticketmaster has no venue with these names")

    params = {
        "apikey": key,
        "venueId": ",".join(ids),
        "startDateTime": window.now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "includeTBA": "yes",
        "includeTBD": "yes",
        "sort": "date,asc",
        "size": 200,
    }
    if settings.get("classification"):
        params["classificationName"] = settings["classification"]
    if settings.get("keyword"):
        params["keyword"] = settings["keyword"]
    by_slot, page, pages = {}, 0, 1
    while page < min(pages, 5):  # Ticketmaster only serves the first 1,000
        data = fetch_json(f"{api}/events.json?{urlencode({**params, 'page': page})}")
        pages, page = data["page"]["totalPages"], page + 1
        for item in data.get("_embedded", {}).get("events", []):
            dates = item["dates"]
            start = dates["start"]
            if dates.get("status", {}).get("code") in ("cancelled", "postponed"):
                continue
            if "localDate" not in start:
                continue
            stamp = start["localDate"]
            if start.get("localTime") and not start.get("timeTBA"):
                stamp += "T" + start["localTime"]
            venue = item["_embedded"]["venues"][0]
            kinds = [
                part.get("name", "")
                for c in item.get("classifications", [])
                for part in (c.get("segment", {}), c.get("genre", {}), c.get("subGenre", {}))
            ]
            event = Event(
                source=name,
                uid=item["id"],
                title=clean(item["name"]),
                start=parse_time(stamp),
                venue=", ".join(
                    p for p in (venue["name"], venue.get("address", {}).get("line1")) if p
                ),
                url=item["url"],
                # "Arts & Theatre" covers comedy too, so it says nothing useful.
                text=" ".join(k for k in kinds if k != "Arts & Theatre"),
            )
            # VIP and package listings share a slot with the real show, which
            # has the shortest name.
            kept = by_slot.get((venue["id"], stamp))
            if not kept or len(event.title) < len(kept.title):
                by_slot[(venue["id"], stamp)] = event
    return list(by_slot.values())


SOURCE_TYPES = {
    "mlb": mlb,
    "nhl": nhl,
    "goofs": goofs,
    "wilbur": wilbur,
    "jsonld": jsonld,
    "ticketmaster": ticketmaster,
}


# ------------------------------------------------------------ Added sources

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def weekly_dates(weekday: str, window: Window) -> list[date]:
    target = WEEKDAYS.index(weekday.lower())
    first = window.first + timedelta(days=(target - window.first.weekday()) % 7)
    return [first + timedelta(weeks=n) for n in range((window.last - first).days // 7 + 1)]


def at(day: date, clock: str | None) -> datetime | date:
    if not clock:
        return day
    hour, minute = (int(x) for x in clock.split(":")[:2])
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=TZ)


def weekly(name: str, settings: dict, window: Window) -> list[Event]:
    """Something on the same night(s) every week, typed into config.toml.

    Either weekday + time, or days = { monday = "20:00", saturday = "16:00" }.
    """
    days = settings.get("days") or {settings["weekday"]: settings.get("time")}
    return [
        Event(
            source=name,
            uid=day.isoformat(),
            title=settings["title"],
            start=at(day, clock),
            venue=settings["venue"],
            url=settings["url"],
            details=settings.get("details", ""),
        )
        for weekday, clock in days.items()
        for day in weekly_dates(weekday, window)
    ]


def ld_blocks(page: str) -> list:
    blocks = []
    for block in re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', page, re.S):
        try:
            blocks.append(json.loads(block))
        except json.JSONDecodeError:
            continue  # one broken block shouldn't hide the rest
    return blocks


def find_typed(node, wanted: set[str]) -> list[dict]:
    found = []
    if isinstance(node, list):
        for item in node:
            found += find_typed(item, wanted)
    elif isinstance(node, dict):
        kinds = node.get("@type", "")
        if set(kinds if isinstance(kinds, list) else [kinds]) & wanted:
            found.append(node)
        for value in node.values():
            found += find_typed(value, wanted)
    return found


def trivianearme(name: str, settings: dict, window: Window) -> list[Event]:
    """Weekly trivia nights from TriviaNearMe city pages, kept to nearby towns."""
    towns = {t.lower() for t in settings["towns"]}
    venues = {}
    for page in fetch_all([f"https://trivianearme.net/{p}" for p in settings["pages"]]):
        for place in find_typed(ld_blocks(page), {"LocalBusiness"}):
            street = place.get("address", {}).get("streetAddress", "")
            town = re.search(r",\s*([^,]+?),\s*(?:MA|Massachusetts)\b", street)
            if town and town.group(1).strip().lower() in towns:
                venues[place["@id"]] = street
    if not venues:
        raise ValueError("no venues found in the listed towns")
    events = []
    for (url, street), page in zip(venues.items(), fetch_all(list(venues))):
        blocks = ld_blocks(page)
        bars = find_typed(blocks, {"LocalBusiness"})
        for night in find_typed(blocks, {"Event"}):
            host = bars[0]["name"] if bars else night.get("location", {}).get("name", "a bar")
            host = re.split(r" - | \(", host)[0].strip()
            for schedule in night.get("eventSchedule") or []:
                weekday = schedule["byDay"].rsplit("/", 1)[-1]
                if schedule.get("repeatFrequency", "P1W") != "P1W" or weekday.lower() not in WEEKDAYS:
                    continue  # monthly nights are rare; skip rather than guess
                spot = (bars[0] if bars else {}).get("geo") or night.get("location", {}).get("geo") or {}
                try:
                    geo = (round(float(spot["latitude"]), 5), round(float(spot["longitude"]), 5))
                except (KeyError, TypeError, ValueError):
                    geo = None
                for day in weekly_dates(weekday, window):
                    events.append(
                        Event(
                            source=name,
                            uid=f"{url}|{day}|{schedule.get('startTime')}",
                            title=f"Trivia at {host}",
                            start=at(day, schedule.get("startTime")),
                            venue=f"{host}, {street}",
                            url=url,
                            details=clean(night.get("description", ""))[:300],
                            geo=geo,
                        )
                    )
    return events


def big_night_live(name: str, settings: dict, window: Window) -> list[Event]:
    page = fetch("https://bignightlive.com/events")
    cards = re.split(r'(?=<div itemtype="https://schema.org/Event")', page)[1:]
    if not cards:
        raise ValueError("no event cards found; the site may have changed")
    events = []
    for card in cards:
        title = re.search(r'itemprop="name"[^>]*>(.*?)</', card, re.S)
        stamp = re.search(r'itemprop="startDate" data-raw="([^"]+)"', card)
        link = re.search(r'class="event-card_buttons".*?href="([^"]+)"', card, re.S)
        if not title or not stamp:
            continue
        start = datetime.strptime(stamp.group(1), "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
        events.append(
            Event(
                source=name,
                uid=f"{clean(title.group(1))}|{stamp.group(1)}",
                title=clean(title.group(1)),
                start=start,
                venue="Big Night Live, 110 Causeway St, Boston, MA",
                url=html.unescape(link.group(1)) if link else "https://bignightlive.com/events",
                details="Time shown is when doors open",
            )
        )
    return events


def parse_date_list(text: str) -> list[date]:
    """'May 29-30, June 1-2 & June 21-22, 2027' -> six dates."""
    year = re.search(r"\b(20\d\d)\b", text)
    if not year:
        return []
    text = text.replace(year.group(1), "")
    days, month = [], None
    for word, first, last in re.findall(r"([A-Za-z]+)?\.?\s*(\d{1,2})(?:\s*-\s*(\d{1,2}))?(?!\d)", text):
        if word and word[:3].lower() in MONTHS:
            month = MONTHS[word[:3].lower()]
        elif word or not month:
            continue
        if int(first) > 31:
            continue
        for d in range(int(first), int(last or first) + 1):
            days.append(date(int(year.group(1)), month, d))
    return days


def fenway_concerts(name: str, settings: dict, window: Window) -> list[Event]:
    base = "https://www.mlb.com"
    index = fetch(f"{base}/redsox/tickets/concerts")
    links = sorted(set(re.findall(r'href="(/redsox/tickets/concerts/[a-z0-9-]+)"', index)))
    if not links:
        raise ValueError("no concert pages found")
    events = []
    for link, page in zip(links, fetch_all([base + l for l in links])):
        text = clean(re.sub(r"(?s)<(script|style)\b.*?</\1>", "", page))
        og_title = re.search(r'<meta property="og:title" content="([^"|]+)', page)
        # The page's own date line follows its heading: "<h1 text> ... at Fenway Park <dates>"
        h1 = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S)
        rest = text[text.find(clean(h1.group(1))):] if h1 else ""
        heading = re.search(r" at Fenway Park ((?:[A-Z][a-z]+\.? [\d\-–, &]+)+20\d\d)", rest)
        if not og_title or not heading:
            raise ValueError(f"no dates found on {link}")
        show = re.search(r"Show ?time: (\d{1,2})(?::(\d\d))? ?([ap])\.?m", text, re.I)
        clock = None
        if show:
            hour = int(show.group(1)) % 12 + (12 if show.group(3).lower() == "p" else 0)
            clock = f"{hour}:{show.group(2) or '00'}"
        title = html.unescape(og_title.group(1)).strip()
        for day in parse_date_list(heading.group(1).replace("–", "-")):
            events.append(
                Event(
                    source=name,
                    uid=f"{link}|{day}",
                    title=title,
                    start=at(day, clock),
                    venue="Fenway Park, 4 Jersey St, Boston, MA",
                    url=base + link,
                )
            )
    return events


def broadway_in_boston(name: str, settings: dict, window: Window) -> list[Event]:
    """Touring shows; each run becomes one multi-day entry."""
    page = fetch("https://boston.broadway.com/shows/")
    cards = re.findall(r'engagement-card__content-lockup">(.*?)</ul>', page, re.S)
    if not cards:
        raise ValueError("no shows found; the site may have changed")
    events = []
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
        events.append(
            Event(
                source=name,
                uid=link.group(1),
                title=clean(link.group(2)),
                start=first,
                end=last,
                venue=where,
                url=link.group(1),
                details=f"Runs {dates}",
            )
        )
    return events


def boston_ballet(name: str, settings: dict, window: Window) -> list[Event]:
    """One multi-day entry per production."""
    index = fetch("https://www.bostonballet.org/")
    links = sorted(set(re.findall(r'href="(https://www\.bostonballet\.org/performances/[a-z0-9-]+/)"', index)))
    events, seen = [], set()
    for link, page in zip(links, fetch_all(links)):
        for series in find_typed(ld_blocks(page), {"EventSeries"}):
            if series["name"] in seen:
                continue
            seen.add(series["name"])
            first = date.fromisoformat(series["startDate"][:10])
            last = date.fromisoformat((series.get("endDate") or series["startDate"])[:10])
            events.append(
                Event(
                    source=name,
                    uid=series["name"],
                    title=f"Boston Ballet: {clean(series['name'])}",
                    start=first,
                    end=last,
                    venue="Citizens Opera House, 539 Washington St, Boston, MA",
                    url=series.get("url") or link,
                    details=f"Runs {first:%b %-d} to {last:%b %-d}",
                )
            )
    if not events and links:
        raise ValueError("no productions found; the site may have changed")
    return events


# ------------------------------------------------------------- Small clubs

def squarespace_events(name: str, settings: dict, window: Window) -> list[Event]:
    """A Squarespace events page (the normal page, not its blocked JSON view)."""
    return parse_squarespace(name, settings, fetch(settings["url"]), window)


def parse_squarespace(name: str, settings: dict, page: str, window: Window) -> list[Event]:
    base = settings["url"]
    articles = re.findall(r'<article class="eventlist-event eventlist-event--upcoming.*?</article>', page, re.S)
    if "eventlist" not in page:
        raise ValueError("no Squarespace event list on the page; the site may have changed")
    root = re.match(r"https?://[^/]+", base).group(0)
    events = []
    for article in articles:
        link = re.search(r'class="eventlist-title"><a href="([^"]+)"[^>]*>(.*?)</a>', article, re.S)
        day = re.search(r'<time class="event-date" datetime="(\d{4}-\d\d-\d\d)"', article)
        if not (link and day):
            continue
        first = date.fromisoformat(day.group(1))
        if not window.has(first):
            continue
        start_at = re.search(r'class="event-time-24hr-start"[^>]*>(\d{1,2}:\d\d)', article)
        end_at = re.search(r'class="event-time-12hr-end" datetime="(\d{4}-\d\d-\d\d)">(\d{1,2}:\d\d)\s*([AP]M)', article)
        start = at(first, start_at.group(1) if start_at else None)
        end = None
        if end_at and start_at:
            clock = datetime.strptime(f"{end_at.group(2)} {end_at.group(3)}", "%I:%M %p").strftime("%H:%M")
            end = at(date.fromisoformat(end_at.group(1)), clock)
            if end <= start:
                end = None
        excerpt = re.search(r'<div class="eventlist-excerpt">(.*?)</div>', article, re.S)
        events.append(
            Event(
                source=name,
                uid=link.group(1),
                title=clean(link.group(2)),
                start=start,
                end=end,
                venue=settings["venue"],
                url=root + link.group(1) if link.group(1).startswith("/") else link.group(1),
                details=clean(excerpt.group(1))[:300] if excerpt else "",
            )
        )
    return events


def ticketweb_wordpress(name: str, settings: dict, window: Window) -> list[Event]:
    """WordPress sites using TicketWeb's event-list plugin (the Middle East)."""
    rooms = settings.get("rooms", {})
    shows = {}
    for page in fetch_all(settings["pages"]):
        blocks = page.split('class="tw-section"')[1:]
        if "tw-plugin-upcoming-event-list" not in page and not blocks:
            raise ValueError("TicketWeb event list not found; the site may have changed")
        for block in blocks:
            link = re.search(r'<div class="tw-name">\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
            stamp = re.search(r'title="[^"]*\| (\d{1,2}) (\w+) (\d{1,2}:\d\d [AP]M)"', block)
            if not (link and stamp):
                continue
            url = html.unescape(link.group(1))
            event_id = re.search(r"/(\d+)(?:\?|$)", url)
            if not event_id or event_id.group(1) in shows:
                continue
            day_num, month_name, clock = stamp.groups()
            month = datetime.strptime(month_name[:3], "%b").month
            # No year on the page: the next time that date comes round.
            year = window.first.year + (1 if (month, int(day_num)) < (window.first.month, window.first.day) else 0)
            when = datetime.strptime(f"{year} {month} {day_num} {clock}", "%Y %m %d %I:%M %p").replace(tzinfo=TZ)
            if not window.has(when.date()):
                continue
            room = clean(re.search(r'tw-venue-name">(.*?)</span>', block, re.S).group(1)).lstrip("@ ") \
                if "tw-venue-name" in block else ""
            prefix = re.search(r'<div class="tw-prefix">(.*?)</div>', block, re.S)
            price = re.search(r'<span class="tw-price">(.*?)</span>', block, re.S)
            age = re.search(r'<div class="tw-age-restriction">(.*?)</div>', block, re.S)
            notes = [clean(x.group(1)) for x in (price, age) if x and clean(x.group(1))]
            presenter = clean(prefix.group(1)) if prefix else ""
            if presenter.lower().startswith("the middle east"):
                presenter = ""  # the house presents nearly everything; only outside promoters are news
            shows[event_id.group(1)] = Event(
                source=name,
                uid=event_id.group(1),
                title=clean(link.group(2)),
                start=when,
                venue=rooms.get(room, settings["venue"]),
                url=url.split("?")[0],
                details=" · ".join(x for x in [presenter.rstrip(":"), *notes] if x),
            )
    return list(shows.values())


def tunehatch(name: str, settings: dict, window: Window) -> list[Event]:
    """Venues that list shows on TuneHatch (the Cantab). Public, published shows only."""
    events = []
    start_after = datetime.combine(window.first, datetime.min.time(), TZ).astimezone().isoformat()
    for venue_id in settings["venue_ids"]:
        offset = 0
        while True:
            query = urlencode({
                "limit": 50, "offset": offset, "venue_id": venue_id,
                "created_by_key": f"venue:{venue_id}", "published": "true", "private": "false",
                "lineup_or_creator_only": "true", "sort_direction": "asc",
                "starts_after": start_after,
            })
            reply = fetch_json(f"https://tunehatch.com/api/v1/shows?{query}")
            if not reply.get("success"):
                raise ValueError("TuneHatch didn't return shows")
            for show in reply["data"]:
                start = parse_time(show["startsAt"])
                if show.get("private") or not show.get("published") or not window.has(start.date()):
                    continue
                end = parse_time(show["endsAt"]) if show.get("endsAt") else None
                title = re.sub(r"\s*[-–]\s*TIX ON \w+\s*$", "", show["name"], flags=re.I).strip()
                room = show.get("venueName") or "Cantab Lounge"
                notes = [show.get("genre") or "", f"{show['minAge']}+" if show.get("minAge") else "",
                         clean(show.get("about") or "")]
                events.append(
                    Event(
                        source=name,
                        uid=show["id"],
                        title=title,
                        start=start,
                        end=end if end and end > start else None,
                        venue=f"{room}, {show.get('streetAddress') or settings['address']}, Cambridge, MA",
                        url=show.get("externalTicketURL") or f"https://tunehatch.com/shows/{show['slug']}",
                        details=" · ".join(n for n in notes if n)[:300],
                        geo=(show["venueLatitude"], show["venueLongitude"])
                        if show.get("venueLatitude") and show.get("venueLongitude") else None,
                    )
                )
            offset += len(reply["data"])
            if not reply["data"] or offset >= reply.get("pagination", {}).get("total", 0):
                break
            if start.date() > window.last:
                break
    return events


def huntington(name: str, settings: dict, window: Window) -> list[Event]:
    """Huntington Theatre productions from the public Plays and Events page.

    One multi-day entry per production. (Performance times come only from the
    site's calendar data, which is under /admin/ - disallowed by robots.txt.)
    Digital streams are skipped: not in person.
    """
    page = fetch(settings.get("url", "https://www.huntingtontheatre.org/plays-and-events/"))
    return parse_huntington(name, page, window)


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


def eventbrite(name: str, settings: dict, window: Window) -> list[Event]:
    """A venue's own events on Eventbrite, through Eventbrite's API with your key.

    Settings: organizer_id (from any of their event pages), optional
    venue_names to keep only some of the organizer's venues.
    """
    key = os.environ.get("EVENTBRITE_API_KEY")
    if not key:
        raise Skip("no Eventbrite key yet")
    wanted = set(settings.get("venue_names", []))
    events, token = [], ""
    for _ in range(10):  # 50 per page
        query = {"status": "live", "order_by": "start_asc", "expand": "venue",
                 "start_date.range_end": (window.now + timedelta(days=window.days)).strftime("%Y-%m-%dT%H:%M:%SZ")}
        if token:
            query["continuation"] = token
        data = fetch_json(f"https://www.eventbriteapi.com/v3/organizers/{settings['organizer_id']}/events/?{urlencode(query)}",
                          headers={"Authorization": f"Bearer {key}"})
        for item in data.get("events", []):
            venue = item.get("venue") or {}
            if wanted and venue.get("name") not in wanted:
                continue
            if item.get("online_event") or item.get("listed") is False:
                continue
            start = datetime.fromisoformat(item["start"]["utc"].replace("Z", "+00:00"))
            end = datetime.fromisoformat(item["end"]["utc"].replace("Z", "+00:00")) if item.get("end") else None
            if end and end < window.now:
                continue
            address = (venue.get("address") or {}).get("address_1")
            place = settings.get("rename", {}).get(venue.get("name"), venue.get("name") or settings.get("venue", ""))
            lat, lon = (venue.get("address") or {}).get("latitude"), (venue.get("address") or {}).get("longitude")
            events.append(Event(
                source=name, uid=item["id"], title=clean(item["name"]["text"]),
                start=start, end=end if end and end - start < timedelta(hours=12) else None,
                venue=", ".join(p for p in (place, address, (venue.get("address") or {}).get("city")) if p),
                url=item["url"].split("?")[0],
                details=clean(item.get("summary") or "")[:300],
                geo=(float(lat), float(lon)) if lat and lon else None,
            ))
        page = data.get("pagination", {})
        if not page.get("has_more_items"):
            break
        token = page.get("continuation", "")
    return events


SOURCE_TYPES.update(
    eventbrite=eventbrite,
    huntington=huntington,
    squarespace_events=squarespace_events,
    ticketweb_wordpress=ticketweb_wordpress,
    tunehatch=tunehatch,
    weekly=weekly,
    trivianearme=trivianearme,
    big_night_live=big_night_live,
    fenway_concerts=fenway_concerts,
    broadway_in_boston=broadway_in_boston,
    boston_ballet=boston_ballet,
)
