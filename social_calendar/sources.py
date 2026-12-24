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
from urllib.parse import urlencode, urlsplit

from .http import allowed as http_allowed, fetch, fetch_json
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


def meta_description(page: str) -> str:
    """The page's description of itself, as search engines are given it."""
    found = re.search(r'<meta (?:name|property)="(?:og:)?description"\s+content="([^"]*)"', page)
    return found.group(1) if found else ""


def fetch_all(urls: list[str], *, tolerant: bool = False) -> list[str]:
    """Fetch several pages; tolerant=True gives "" for any page that fails."""
    def one(url):
        try:
            return fetch(url)
        except Exception:
            if not tolerant:
                raise
            return ""
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(one, urls))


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
    # Titles are remembered between runs (settings["_memory"], saved by the
    # sync), so only new shows and the next two days' shows are re-read.
    memory = settings.get("_memory")
    titles = memory.setdefault("titles", {}) if memory is not None else {}
    soon = window.first + timedelta(days=2)
    wanted = [url for url, start in shows.items() if url not in titles or start.date() <= soon]
    abouts = {}  # only of the pages read this time; events.save() keeps the ones it has
    for url, page in zip(wanted, fetch_all(wanted)):
        found = re.search(r"<title>(.*?)</title>", page, re.S)
        if not found:
            raise ValueError(f"no title on {url}")
        # "Name - Dec 18, 2026 | Goofs Comedy Club"
        titles[url] = re.sub(r" - \w{3} \d{1,2}, \d{4} \|.*$", "", clean(found.group(1)))
        abouts[url] = goofs_about(page, titles[url])
    for url in [u for u in titles if u not in shows]:
        del titles[url]  # past or cancelled
    events = []
    for url, start in shows.items():
        title = titles[url]
        events.append(
            Event(
                source=name,
                uid=url.rsplit("/", 1)[1],
                title=title,
                start=start,
                venue="Goofs Comedy Club, 432 McGrath Hwy, Somerville, MA",
                url=url,
                about=abouts.get(url, ""),
            )
        )
    return events


def goofs_about(page: str, title: str) -> str:
    """The show's own description, from the data its page is drawn from. Its stock
    texts are left out: one fits any night, the other is also on shows that do name their headliner."""
    found = re.search(r'\\"showType\\":(?:null|\\"[^"]*\\"),\\"description\\":\\"(.*?)(?<!\\)\\"[,}]', page)
    try:
        about = json.loads(json.loads(f'"\\"{found.group(1)}\\""')) if found else ""
    except ValueError:
        return ""
    if about.startswith("Experience live stand-up") or "surprise headliner" in about and "secret" not in title.lower():
        return ""
    return about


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
                    about=body.group(1) if body else "",
                )
            )
    return events


def jsonld(name: str, settings: dict, window: Window) -> list[Event]:
    """Any page that embeds schema.org Event data."""
    return parse_jsonld(name, settings, fetch(settings["url"]))


def tidy_title(title: str, settings: dict) -> str:
    """Drop a source's boilerplate from titles: settings title_drop = [regex, ...]."""
    for pattern in settings.get("title_drop", []):
        title = re.sub(pattern, "", title, flags=re.I).strip(" -–:|")
    return title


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
        if "," in settings["venue"]:
            address = ""  # config.toml already gives it
        offers = node.get("offers") or {}
        offers = offers[0] if isinstance(offers, list) and offers else offers
        price = offers.get("price") if isinstance(offers, dict) else None
        end = parse_time(node["endDate"]) if node.get("endDate") else None
        url = node.get("url") or settings["url"]
        events.append(
            Event(
                source=name,
                uid=f"{node.get('@id') or url}|{node['startDate']}",
                title=tidy_title(clean(node["name"]), settings),
                start=parse_time(node["startDate"]),
                end=end if isinstance(end, datetime) else None,
                venue=", ".join(p for p in (settings["venue"], address) if p),
                url=url,
                details=f"From ${price}" if price else "",
                text=clean(node.get("description") or ""),
                about=node.get("description") or "",
                price=money(f"${price}") if price not in (None, "") else None,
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
    week_of_month = 1 keeps only the first such day of each month.
    """
    days = settings.get("days") or {settings["weekday"]: settings.get("time")}
    first = date.fromisoformat(settings["from"]) if settings.get("from") else None
    last = date.fromisoformat(settings["until"]) if settings.get("until") else None
    skipped = {date.fromisoformat(d) for d in settings.get("skip_dates", [])}

    nth = int(settings.get("week_of_month") or 0)

    def on(day):
        return (not nth or (day.day - 1) // 7 + 1 == nth) and (not first or day >= first) and (not last or day <= last) and day not in skipped

    return [
        Event(
            source=name,
            uid=day.isoformat(),
            title=settings["title"],
            start=at(day, clock),
            venue=settings["venue"],
            url=settings["url"],
            details=settings.get("details", ""),
            price=float(settings["price"]) if settings.get("price") is not None else None,
        )
        for weekday, clock in days.items()
        for day in weekly_dates(weekday, window)
        if on(day)
    ]


def ld_blocks(page: str) -> list:
    blocks = []
    for block in re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', page, re.S):
        try:
            blocks.append(json.loads(block, strict=False))  # some have raw line breaks in their text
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
                            about=night.get("description", ""),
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


def performances(first: date, last: date, stamps, window: Window, *, uid: str, **shared) -> list[Event]:
    """A run as one event per performance, or as a single multi-day event when
    the times aren't known or don't cover the run's own dates.

    The opening performance keeps the run's id, so a star on the run stays."""
    stamps = sorted({s.replace(tzinfo=TZ) for s in stamps})
    # Once a run is open, a site may list only what's left of it.
    covered = stamps and stamps[-1].date() == last and (
        stamps[0].date() == first or first <= window.first and first <= stamps[0].date())
    if not covered:
        return [Event(uid=uid, start=first, end=last if last != first else None,
                      details=f"Runs {first:%b %-d} to {last:%b %-d}" if last != first else "", **shared)]
    opening = stamps[0] if stamps[0].date() == first else None
    return [Event(uid=uid if s == opening else f"{uid}|{s:%Y-%m-%dT%H:%M}", start=s, **shared) for s in stamps]


def clock_time(day: date, text: str) -> datetime:
    """"7:30 pm", "7pm" or "11AM" on a day."""
    hour, minute, half = re.match(r"(\d{1,2})(?::(\d\d))?\s*([ap])", text.strip().lower()).groups()
    return datetime(day.year, day.month, day.day, int(hour) % 12 + (12 if half == "p" else 0), int(minute or 0))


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
                about=excerpt.group(1) if excerpt else "",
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
                price=(0.0 if price and "free" in clean(price.group(1)).lower() else money(clean(price.group(1)))) if price else None,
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
                        about=show.get("about") or "",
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


def eventbrite_price(item: dict) -> float | None:
    if item.get("is_free"):
        return 0.0
    low = ((item.get("ticket_availability") or {}).get("minimum_ticket_price") or {}).get("major_value")
    try:
        return float(low) if low is not None else None
    except ValueError:
        return None


def eventbrite(name: str, settings: dict, window: Window) -> list[Event]:
    """A venue's own events on Eventbrite, through Eventbrite's API with your key.

    Settings: organizer_id (from any of their event pages), optional
    venue_names or cities to keep only some of the organizer's venues; rename
    (their name for a venue -> ours, or our whole "name, address"); title_drop.
    """
    key = os.environ.get("EVENTBRITE_API_KEY")
    if not key:
        raise Skip("no Eventbrite key yet")
    wanted, cities = set(settings.get("venue_names", [])), set(settings.get("cities", []))
    events, token = [], ""
    for _ in range(10):  # 50 per page
        query = {"status": "live", "order_by": "start_asc", "expand": "venue,ticket_availability",
                 "start_date.range_end": (window.now + timedelta(days=window.days)).strftime("%Y-%m-%dT%H:%M:%SZ")}
        if token:
            query["continuation"] = token
        data = fetch_json(f"https://www.eventbriteapi.com/v3/organizers/{settings['organizer_id']}/events/?{urlencode(query)}",
                          headers={"Authorization": f"Bearer {key}"})
        for item in data.get("events", []):
            venue = item.get("venue") or {}
            if wanted and venue.get("name") not in wanted:
                continue
            if cities and (venue.get("address") or {}).get("city") not in cities:
                continue
            if item.get("online_event") or item.get("listed") is False:
                continue
            start = datetime.fromisoformat(item["start"]["utc"].replace("Z", "+00:00"))
            end = datetime.fromisoformat(item["end"]["utc"].replace("Z", "+00:00")) if item.get("end") else None
            if end and end < window.now:
                continue
            address = (venue.get("address") or {}).get("address_1")
            place = settings.get("rename", {}).get(venue.get("name"), venue.get("name") or settings.get("venue", ""))
            city = (venue.get("address") or {}).get("city")
            if "," in settings.get("rename", {}).get(venue.get("name"), ""):
                address = city = None  # our name includes the address
            lat, lon = (venue.get("address") or {}).get("latitude"), (venue.get("address") or {}).get("longitude")
            events.append(Event(
                source=name, uid=item["id"], title=tidy_title(clean(item["name"]["text"]), settings),
                start=start, end=end if end and end - start < timedelta(hours=12) else None,
                venue=", ".join(p for p in (place, address, city) if p),
                url=item["url"].split("?")[0],
                details=clean(item.get("summary") or "")[:300],
                about=item.get("summary") or "",
                geo=(float(lat), float(lon)) if lat and lon else None,
                price=eventbrite_price(item),
            ))
        page = data.get("pagination", {})
        if not page.get("has_more_items"):
            break
        token = page.get("continuation", "")
    return events


def money(text: str) -> float | None:
    """The lowest dollar amount in a bit of text: "$25-$45" -> 25.0."""
    found = [float(x.replace(",", "")) for x in re.findall(r"\$\s*(\d[\d,]*(?:\.\d\d)?)", text)]
    return min(found) if found else None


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


def google_showtimes(name: str, settings: dict, window: Window) -> list[Event]:
    """A movie theater's next 7 days, as Google shows them, through SerpApi (our
    key; 250 free searches a month, and this uses one or two a run). Settings:
    theater = its name on Google, venue, url."""
    key = os.environ.get("SERPAPI_API_KEY")
    if not key:
        raise Skip("no SerpApi key yet")
    # Google leaves the showtimes out of some searches, so ask a second way.
    for search in (settings["theater"], settings["theater"] + " movie times"):
        query = urlencode({"engine": "google", "q": search, "location": settings["location"],
                           "hl": "en", "gl": "us", "api_key": key})
        data = fetch_json(f"https://serpapi.com/search.json?{query}", attempts=2)
        if events := parse_google_showtimes(name, settings, data, window):
            return events
    raise ValueError("Google showed no showtimes")  # not "everything's cancelled"


def parse_google_showtimes(name: str, settings: dict, data: dict, window: Window) -> list[Event]:
    if (data.get("knowledge_graph") or {}).get("title") != settings["theater"]:
        return []  # some other theater's
    formats: dict[tuple[str, datetime], list[str]] = {}
    for listed in data.get("showtimes") or []:
        if listed["day"] in ("Today", "Tomorrow"):
            day = window.first + timedelta(days=listed["day"] == "Tomorrow")
        else:  # "Dec 26"; the year is this one, or next once December is over
            month = datetime.strptime(listed["date"].split()[0], "%b").month
            day = date(window.first.year + (month < window.first.month), month, int(listed["date"].split()[1]))
        for film in listed.get("movies") or []:
            for showing in film["showing"]:
                for text in showing["time"]:
                    clock = datetime.strptime(text.replace(" ", "").upper(), "%I:%M%p")
                    # 12:15am is listed with the evening before it.
                    start = at(day + timedelta(days=clock.hour < 4), clock.strftime("%H:%M"))
                    kinds = formats.setdefault((clean(film["name"]), start), [])
                    if showing.get("type") and showing["type"] not in kinds:
                        kinds.append(showing["type"])
    # Titles stay plain, so a film shares a row with other theaters showing it.
    # Two screens at the same time are one event.
    return [Event(
        source=name, uid=f"{title}|{start.isoformat()}", title=title, start=start,
        venue=settings["venue"], url=settings["url"], details=" · ".join(kinds),
    ) for (title, start), kinds in formats.items()]


GOOGLE_DAYS = 7  # between searches for a venue: SerpApi's free plan allows 250 a month
GOOGLE_NOTE = "Check the date and time with the venue. This listing comes from Google, which misses some shows here."
# Words that don't tell one act from another.
COMMON = set("the a an and at in of on for with w vs live presents tickets ticket tour concert show music night evening "
             "boston ma early late ages 18 21 all return to".split())


def google_events(name: str, settings: dict, window: Window) -> list[Event]:
    """A venue's shows as Google lists them, through SerpApi (our key; one search
    for each of `searches`, every GOOGLE_DAYS days; in between, the last results
    are used again). Google finds only some of the shows, a different set each
    search, and its start times are often wrong, so events get a date and no
    time. Settings: searches, hall = the venue's name on Google, location,
    venue, url. Use with show_unknown_times and partial."""
    key = os.environ.get("SERPAPI_API_KEY")
    if not key:
        raise Skip("no SerpApi key yet")
    memory = settings.get("_memory")  # kept between syncs, but only when all went well
    memory = {} if memory is None else memory
    asked = [settings["hall"], *settings["searches"]]
    checked = memory.get("checked")
    due = not checked or memory.get("asked") != asked or (window.first - date.fromisoformat(checked)).days >= GOOGLE_DAYS
    if due:
        listed = []
        for search in settings["searches"]:
            query = urlencode({"engine": "google_events", "q": search, "location": settings["location"],
                               "hl": "en", "gl": "us", "api_key": key})
            listed += fetch_json(f"https://serpapi.com/search.json?{query}", attempts=2).get("events_results") or []
        shows = parse_google_events(settings, listed, window.first, memory.get("shows", []))
        if not shows:
            raise ValueError("Google listed no events there")
        memory.update(checked=window.first.isoformat(), asked=asked, shows=shows)
    return [Event(source=name, uid=show["uid"], title=show["title"], start=date.fromisoformat(show["day"]),
                  venue=settings["venue"], url=settings["url"], details=GOOGLE_NOTE, text=show["type"])
            for show in memory["shows"]]


def parse_google_events(settings: dict, listed: list[dict], today: date, before: list[dict] = ()) -> list[dict]:
    """The shows listed, as {uid, day, title, type}. One that was there `before`
    keeps its uid and title, however Google words it this time."""
    def act(title):
        return set(re.findall(r"[^\W_]+", title.lower())) - COMMON - set(re.findall(r"\w+", settings["hall"].lower()))

    shows: list[dict] = []
    # Shortest first: one show can be listed several ways, and that's the plainest.
    for item in sorted(listed, key=lambda i: (len(i.get("title") or ""), i.get("title") or "")):
        if settings["hall"].lower() not in ((item.get("venue") or {}).get("name") or "").lower():
            continue  # somewhere else in town
        dates = item.get("date") or {}
        day = coming_date(dates.get("start_date") or "", today)
        title = re.sub(r"\s+tickets$", "", clean(item.get("title") or ""), flags=re.I)
        if not day or not act(title):  # or it only names the venue
            continue
        # "Feb 7, 3:00 AM" is the show on the evening of the 6th.
        if re.search(r"\b(12|[1-5]):\d\d AM", dates.get("when") or ""):
            day -= timedelta(days=1)

        def same(show):
            return show["day"] == day.isoformat() and act(show["title"]) & act(title)

        if any(same(show) for show in shows):
            continue
        old = next((show for show in before if same(show)), None)
        uid = f"{day}|{' '.join(sorted(act(title)))}"
        shows.append(dict(old) if old else {"uid": uid, "day": day.isoformat(), "title": title, "type": item.get("type") or ""})
    return sorted(shows, key=lambda show: (show["day"], show["title"]))


def coming_date(text: str, today: date) -> date | None:
    """"Feb 7" as a date: this year's, or next year's if that was over a week ago."""
    for year in (today.year, today.year + 1):
        try:
            day = datetime.strptime(f"{text} {year}", "%b %d %Y").date()
        except ValueError:  # not a date, or Feb 29 in the wrong year
            continue
        if day >= today - timedelta(days=7):
            return day
    return None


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


def crystal_ballroom(name: str, settings: dict, window: Window) -> list[Event]:
    """Crystal Ballroom: one page lists every show, with dates and times."""
    return parse_crystal_ballroom(name, settings, fetch("https://www.crystalballroomboston.com/events/"), window)


def parse_crystal_ballroom(name: str, settings: dict, page: str, window: Window) -> list[Event]:
    events = []
    for block in re.split(r"<article\b", page.split('id="event-listings"', 1)[-1].split("</main>")[0])[1:]:
        link = re.search(r'<h2 class="entry-title"><a href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        meta = clean(block.split('class="event-meta"', 1)[-1].split('class="event-link"')[0].replace("<!--", "").replace("-->", ""))
        when = re.search(r"\b([A-Z][a-z]{2} \d{1,2}, \d{4})\b", meta)
        if not (link and when) or re.search(r"\b(cancell?ed|postponed)\b", clean(block), re.I):
            continue
        day = datetime.strptime(when.group(1), "%b %d, %Y").date()
        if not window.has(day):
            continue
        show = re.search(r"Show (\d{1,2}:\d\d [ap]m)", meta, re.I)
        doors = re.search(r"Doors (\d{1,2}:\d\d [ap]m)", meta, re.I)
        ages = re.search(r"\d\d\+|All Ages", meta)
        notes = [f"Doors {doors.group(1)}" if doors else "", ages.group(0) if ages else "",
                 "Standing room only" if "Standing room only" in meta else "",
                 "Sold out" if re.search(r"\bsold out\b", clean(block), re.I) else ""]
        events.append(Event(
            source=name, uid=f"{urlsplit(link.group(1)).path}|{day}", title=calm_title(tidy_title(clean(link.group(2)), settings)),
            start=at(day, datetime.strptime(show.group(1).upper(), "%I:%M %p").strftime("%H:%M") if show else None),
            venue="Crystal Ballroom, 55 Davis Square, Somerville, MA", url=link.group(1),
            details=" · ".join(n for n in notes if n),
        ))
    return events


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


ICA_DATE = re.compile(
    r"\w{3}, (\w{3}) (\d{1,2})(?:, (\d{4}))?"            # Thu, Jan 7, 2027
    r"(?:, (\d{1,2})(?::(\d\d))?\s*(AM|PM)?(?:\s*[–-]\s*\d{1,2}(?::\d\d)?\s*(AM|PM))?)?"  # , 5–9 PM
)


def ica(name: str, settings: dict, window: Window) -> list[Event]:
    """ICA Boston's calendar. Event types map to categories in settings.types;
    types listed in settings.skip (kids, virtual...) are left out."""
    return parse_ica(name, settings, fetch("https://www.icaboston.org/calendar"), window)


def parse_ica(name: str, settings: dict, page: str, window: Window) -> list[Event]:
    types_to_category = {k.lower(): v for k, v in settings.get("types", {}).items()}
    skip = {k.lower() for k in settings.get("skip", [])}
    events = []
    for block in page.split('node-event view-mode-related')[1:]:
        link = re.search(r'<h3 class="teaser-title">\s*<a href="([^"]+)">(.*?)</a>', block, re.S)
        if not link:
            continue
        kinds = [clean(k) for k in re.findall(r'event_type\[\]=[^"]*" rel="tag">(.*?)</a>', block)]
        if skip & {k.lower() for k in kinds}:
            continue
        category = next((types_to_category[k.lower()] for k in kinds if k.lower() in types_to_category), "")
        for shown in re.findall(r'<div class="event-date-display">(.*?)</div>', block, re.S):
            m = ICA_DATE.search(clean(shown))
            if not m or not m.group(4):
                continue  # no time given
            month, dom, year, hour, minute, half, end_half = m.groups()
            year = int(year) if year else window.first.year + (1 if datetime.strptime(month, "%b").month < window.first.month - 1 else 0)
            day = datetime.strptime(f"{month} {dom} {year}", "%b %d %Y").date()
            half = half or end_half or "PM"
            clock = datetime.strptime(f"{hour}:{minute or '00'} {half}", "%I:%M %p").strftime("%H:%M")
            if not window.has(day):
                continue
            event = Event(
                source=name, uid=f"{link.group(1)}|{day.isoformat()}|{clock}", title=clean(link.group(2)),
                start=at(day, clock), venue="ICA Boston, 25 Harbor Shore Dr, Boston, MA",
                url=link.group(1), details=" · ".join(kinds), text=" ".join(kinds),
            )
            if "free" in {k.lower() for k in kinds}:
                event.price = 0.0
            event.category = category  # used by categorise() when set
            events.append(event)
    return events


def somerville_city(name: str, settings: dict, window: Window) -> list[Event]:
    """City of Somerville events calendar. Titles matching settings.skip
    (meetings, senior exercise...) are dropped before their pages are read."""
    skip = settings.get("skip", [])
    listed, url = [], "https://www.somervillema.gov/events"
    for page_no in range(settings.get("pages", 4)):
        page = fetch(url)
        listed.extend(parse_somerville_list(page))
        if f"page={page_no + 1}" not in page:
            break
        url = f"https://www.somervillema.gov/calendar?page={page_no + 1}"
    keep = {}
    for path, title, start, end, blurb in listed:
        if any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", title, re.I) for w in skip):
            continue
        if not window.has(start.astimezone(TZ).date()):
            continue
        keep.setdefault(path, (title, start, end, blurb))
    pages = fetch_all([f"https://www.somervillema.gov{p}" for p in keep], tolerant=True)
    events = []
    for (path, (title, start, end, blurb)), page in zip(keep.items(), pages):
        place = re.search(r'<p class="address"[^>]*>(.*?)</p>', page, re.S)
        parts = [clean(x) for x in re.findall(r'<span class="(?:organization|address-line1|locality)">(.*?)</span>', place.group(1))] if place else []
        if not parts or any(w in " ".join(parts).lower() for w in ("virtual", "zoom", "online")):
            continue  # online, or nowhere to go
        venue = ", ".join(dict.fromkeys(parts + ["MA"]))
        events.append(Event(
            source=name, uid=path, title=title, start=start, end=end, venue=venue,
            url=f"https://www.somervillema.gov{path}", details=blurb[:200], text=blurb, about=blurb,
        ))
    return events


def parse_somerville_list(page: str) -> list[tuple]:
    rows = []
    for row in page.split('<div class="views-row">')[1:]:
        link = re.search(r'<a href="(/events/[^"]+)"[^>]*>(.*?)</a>', row, re.S)
        times = re.findall(r'<time\s+datetime="([^"]+)"', row)
        if not (link and times):
            continue
        start = datetime.fromisoformat(times[0].replace("Z", "+00:00"))
        end = datetime.fromisoformat(times[1].replace("Z", "+00:00")) if len(times) > 1 else None
        blurb = re.search(r'views-field-body"><div class="field-content">(.*?)</div>', row, re.S)
        rows.append((link.group(1), clean(link.group(2)), start, end if end and end - start < timedelta(hours=12) else None,
                     clean(blurb.group(1)) if blurb else ""))
    return rows


def tribe(name: str, settings: dict, window: Window) -> list[Event]:
    """WordPress sites using The Events Calendar, through its public JSON feed
    (the Rockwell, and ones added on the website). settings: site, venue, skip, types."""
    events, page = [], 1
    while page <= 40:
        query = urlencode({"per_page": settings.get("per_page", 50), "page": page, "start_date": f"{window.first} 00:00:00",
                           "end_date": f"{window.last} 23:59:59"})
        data = fetch_json(f"{settings['site'].rstrip('/')}/wp-json/tribe/events/v1/events?{query}")
        for item in data["events"]:
            title = tidy_title(clean(item["title"]), settings)
            if any(re.search(p, title, re.I) for p in settings.get("skip", [])):
                continue
            start = datetime.fromisoformat(item["start_date"]).replace(tzinfo=TZ)
            end = datetime.fromisoformat(item["end_date"]).replace(tzinfo=TZ)
            cost = clean(item.get("cost") or "")
            kinds = [clean(c["name"]) for c in item.get("categories") or []]
            category = next((ours for theirs, ours in settings.get("types", {}).items() if theirs in kinds), "")
            event = Event(
                source=name, uid=str(item["id"]), title=title,
                start=start.date() if item.get("all_day") else start,
                end=end if not item.get("all_day") and timedelta(0) < end - start < timedelta(hours=12) else None,
                venue=settings["venue"], url=item["url"], details=cost,
                text=" ".join([*kinds, clean(item.get("description") or "")]),
                about=item.get("description") or "",
                price=0.0 if cost.lower() == "free" else money(cost),
            )
            if category:
                event.category = category
            events.append(event)
        if page >= int(data.get("total_pages") or 1):
            return events
        page += 1
    return events


# Shows Passim presents elsewhere say so in the title: "Darlingside at Arrow Street Arts".
PASSIM_AWAY = {"Arrow Street Arts": "Arrow Street Arts, 2 Arrow St, Cambridge, MA"}


def passim(name: str, settings: dict, window: Window) -> list[Event]:
    """Club Passim: the live-music page carries its whole calendar as a script."""
    return parse_passim(name, fetch("https://www.passim.org/live-music/"), window)


def parse_passim(name: str, page: str, window: Window) -> list[Event]:
    text = r'"((?:[^"\\]|\\.)*)"'
    events = {}
    for block in re.split(r"\{(?=title:\s*\")", page)[1:]:
        found = {k: m.group(1) for k in ("title", "detail", "date", "link", "showtime", "categories")
                 if (m := re.search(rf"\b{k}:\s*{text}", block))}
        if not {"title", "date", "link", "showtime"} <= found.keys():
            continue
        clock = re.match(r"(\d{1,2})(?::(\d\d))?\s*([AP]M)", found["showtime"], re.I)
        day = date.fromisoformat(found["date"])
        if not clock or not window.has(day):
            continue
        hour, minute, half = clock.groups()
        start = at(day, datetime.strptime(f"{hour}:{minute or '00'} {half.upper()}", "%I:%M %p").strftime("%H:%M"))
        unescape = lambda t: clean(re.sub(r"\\(.)", r"\1", t))
        title = unescape(found["title"])
        away = next((full for place, full in PASSIM_AWAY.items() if title.lower().endswith(f"at {place}".lower())), "")
        events[found["link"], start] = Event(
            source=name, uid=f"{found['link']}|{start.isoformat()}", title=title, start=start,
            venue=away or "Club Passim, 47 Palmer St, Cambridge, MA", url=found["link"],
            details=" · ".join(unescape(found[k]).replace(",", ", ") for k in ("detail", "categories") if found.get(k)),
            about=unescape(found.get("detail", "")),
        )
    if not events:
        raise ValueError("Passim's calendar wasn't found in the page; the site may have changed")
    return list(events.values())


def sinclair(name: str, settings: dict, window: Window) -> list[Event]:
    """The Sinclair: the list has door times; each show's page has the start time.
    Start times are remembered, so only new shows, changed ones and the next
    two days are re-read."""
    shows = parse_sinclair_list(fetch("https://www.sinclaircambridge.com/events/all"), window)
    memory = settings.get("_memory")
    known = memory.setdefault("starts", {}) if memory is not None else {}
    soon = window.first + timedelta(days=2)
    key = lambda show: f"{show['day']} {show['doors']}"
    wanted = [url for url, show in shows.items()
              if known.get(url, {}).get("listed") != key(show) or show["day"] <= soon]
    abouts = {}  # only of the pages read this time; events.save() keeps the ones it has
    for url, page in zip(wanted, fetch_all(wanted, tolerant=True)):
        # About the night, then about the artist.
        abouts[url] = "<p>".join(re.findall(r'(?:Event|Artist) Information</h3>\s*<div class="collapse-wrapper">(.*?)</div>', page, re.S))
        found = re.search(r'class="event_time">Time</label>\s*<span>\s*(\d{1,2}:\d\d [AP]M)', page)
        if found:
            known[url] = {"listed": key(shows[url]), "time": found.group(1)}
    for url in [u for u in known if u not in shows]:
        del known[url]
    events = []
    for url, show in shows.items():
        # A page that couldn't be read falls back to the door time.
        clock = known.get(url, {}).get("time") or show["doors"]
        if not clock:
            continue
        start = at(show["day"], datetime.strptime(clock, "%I:%M %p").strftime("%H:%M"))
        events.append(Event(
            source=name, uid=url.rsplit("/", 1)[1], title=show["title"], start=start,
            venue="The Sinclair, 52 Church St, Cambridge, MA", url=url,
            details=" · ".join(x for x in (show["support"], f"Doors {show['doors']}" if show["doors"] else "", show["age"]) if x),
            about=abouts.get(url, ""),
        ))
    return events


def parse_sinclair_list(page: str, window: Window) -> dict[str, dict]:
    blocks = re.split(r'<div class="entry\b', page)[1:]
    if not blocks:
        raise ValueError("no shows found on the Sinclair's list; the site may have changed")
    shows = {}
    for block in blocks:
        link = re.search(r'<h3[^>]*>\s*<a href="([^"]+/events/detail/\d+)"[^>]*>(.*?)</a>', block, re.S)
        day = re.search(r"(\w{3} \d{1,2}, \d{4})\s*</span>", block)
        if not (link and day) or re.search(r">\s*(Cancelled|Canceled|Postponed)\s*<", block, re.I):
            continue
        when = datetime.strptime(day.group(1), "%b %d, %Y").date()
        if not window.has(when):
            continue
        part = lambda pattern: clean(m.group(1)) if (m := re.search(pattern, block, re.S)) else ""
        shows[link.group(1)] = {
            "title": clean(link.group(2)), "day": when,
            "doors": part(r"Doors\s+(\d{1,2}:\d\d [AP]M)"),
            "support": part(r'<h4 class="supporting[^"]*">(.*?)</h4>'),
            "age": part(r'<span class="age">(.*?)</span>'),
        }
    return shows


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


SMALL_WORDS = {"a", "an", "and", "at", "by", "for", "in", "of", "on", "the", "to", "with"}


def calm_title(title: str) -> str:
    """"THE BAND OF GOLD" -> "The Band of Gold"; titles with any lower case stay."""
    title = re.sub(r"\s+([:,;!?]|['’]S\b)", r"\1", title)
    if title != title.upper():
        return title
    title = re.sub(r"[^\W\d_]+(?:['’][^\W\d_]+)*", lambda m: m.group(0).capitalize(), title)
    return re.sub(r"(?<=[^\W\d_,] )[^\W\d_]+", lambda m: m.group(0).lower() if m.group(0).lower() in SMALL_WORDS else m.group(0), title)


DANCE = re.compile(r"\b(dance (?:theat(?:er|re)|company|troupe)|american modern dance|screendance|choreograph\w*|cirque|circus|step afrika|body percussion)\b", re.I)


def global_arts_live(name: str, settings: dict, window: Window) -> list[Event]:
    """Global Arts Live: one page lists the season, with start times.

    A run of shows is listed as its first and last performance only, so those
    shows' own pages are read for the dates between. The site asks for 10
    seconds between requests, so a few are read per sync, soonest first, and
    remembered; until then the first and last performances are shown.

    Settings: venues = full venue line for each hall name the site uses.
    """
    shows = parse_global_arts_live(fetch("https://www.globalartslive.org/"))
    memory = settings.get("_memory")
    known = memory.setdefault("runs", {}) if memory is not None else {}
    runs = {s["url"]: s for s in shows if len(s["times"]) > 1 and any(window.has(parse_time(t).date()) for t in s["times"])}
    unread = [u for u, s in runs.items() if known.get(u, {}).get("listed") != s["times"]][:3]
    for url, page in zip(unread, fetch_all(unread, tolerant=True)):
        times = performance_times(page)
        if set(runs[url]["times"]) <= set(times):
            known[url] = {"listed": runs[url]["times"], "times": times}
    for url in [u for u in known if u not in runs]:
        del known[url]
    events = []
    for show in shows:
        saved = known.get(show["url"], {})
        times = saved["times"] if saved.get("listed") == show["times"] else show["times"]
        for start in map(parse_time, times):
            if window.has(start.date()):
                events.append(Event(
                    source=name, uid=f"{show['url'].rsplit('/', 1)[1]}-{start:%Y%m%d%H%M}", title=show["title"],
                    start=start, venue=settings.get("venues", {}).get(show["venue"], show["venue"]),
                    url=show["url"], details=show["blurb"], about=show["blurb"],
                    category="theater" if DANCE.search(f"{show['title']} {show['blurb']}") else "",
                ))
    return events


def performance_times(markup: str) -> list[str]:
    found = re.findall(r'class="date-display-single"[^>]*content="(\d{4}-\d\d-\d\dT[^"]+)"', markup)
    return list(dict.fromkeys(found))


def parse_global_arts_live(page: str) -> list[dict]:
    shows = []
    for row in re.split(r'<li class="views-row', page)[1:]:
        title = re.search(r'class="event-links" href="(/content/event_page/\d+)/?">(.*?)</a>', row, re.S)
        venue = re.search(r'href="(?:/content)?/venue/[^"]+">(.*?)</a>', row, re.S)
        times = performance_times(row)
        if not (title and venue and times) or re.search(r"\b(cancell?ed|postponed)\b", clean(row), re.I):
            continue
        blurb = re.search(r'views-field-body">(.*?)(?:<a |</span>)', row, re.S)
        shows.append({"url": "https://www.globalartslive.org" + title.group(1), "title": calm_title(clean(title.group(2))),
                      "venue": clean(venue.group(1)), "times": times, "blurb": clean(blurb.group(1)) if blurb else ""})
    if not shows:
        raise ValueError("no shows found on Global Arts Live's page; the site may have changed")
    return shows


def handel_haydn(name: str, settings: dict, window: Window) -> list[Event]:
    """Handel and Haydn Society: a page per program, each with its dates and hall."""
    listing = fetch("https://handelandhaydn.org/concerts-tickets/")
    links = list(dict.fromkeys(re.findall(r'href="(https://handelandhaydn\.org/concerts/[^"#?]+)"', listing)))
    if not links:
        raise ValueError("no concerts linked from H+H's page; the site may have changed")
    pages = fetch_all(links, tolerant=True)
    if not any(pages):
        raise ValueError("none of H+H's concert pages could be read")
    return [e for url, page in zip(links, pages) for e in parse_handel_haydn(name, url, page, settings, window)]


def parse_handel_haydn(name: str, url: str, page: str, settings: dict, window: Window) -> list[Event]:
    title = re.search(r'<h1 class="entry-title">(.*?)</h1>', page, re.S)
    hall = re.search(r"<h6>Location</h6>\s*<p>(.*?)</p>", page, re.S)
    dates = re.search(r"<h6>Dates</h6>(.*?)<h6>", page, re.S)
    if not (title and hall and dates):
        return []
    overview = re.search(r"<h2>Overview</h2>(.*?)<div", page, re.S)
    events = []
    for day, clock in re.findall(r"(\w+ \d{1,2}, \d{4}) at (\d{1,2}(?::\d\d)? ?[ap]m)", clean(dates.group(1)), re.I):
        clock = clock.replace(" ", "").upper()
        try:
            start = datetime.strptime(f"{day} {clock}", "%B %d, %Y %I:%M%p" if ":" in clock else "%B %d, %Y %I%p").replace(tzinfo=TZ)
        except ValueError:
            continue
        if window.has(start.date()):
            events.append(Event(
                source=name, uid=f"{url.rstrip('/').rsplit('/', 1)[1]}-{start:%Y%m%d%H%M}", title=calm_title(clean(title.group(1))),
                start=start, venue=settings.get("venues", {}).get(clean(hall.group(1)), clean(hall.group(1))),
                url=url, details="Handel and Haydn Society", about=overview.group(1) if overview else "",
            ))
    return events


def aeronaut(name: str, settings: dict, window: Window) -> list[Event]:
    """Aeronaut Brewing: the public data file its events calendar is drawn from."""
    return parse_aeronaut(name, settings, fetch_json(settings["url"]), window)


def parse_aeronaut(name: str, settings: dict, rows: list, window: Window) -> list[Event]:
    """settings: page (link for events without tickets), location, venue,
    skip (the brewery's own types to leave out), types (its types -> our
    categories), series (opening words -> one title for a night whose title
    changes weekly; the rest of the title moves to the details)."""
    needed = {"name", "date", "start", "category", "venue_slug"}
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) and needed <= r.keys() for r in rows):
        raise ValueError("Aeronaut's calendar data has changed layout")
    here = [r for r in rows if r["venue_slug"] == settings["location"]]
    if not here:
        raise ValueError(f"Aeronaut's calendar lists nothing for {settings['location']}")
    events = {}
    for row in here:
        day, kind = date.fromisoformat(row["date"]), row["category"]
        if not window.has(day) or kind in settings.get("skip", []):
            continue
        title, blurb = clean(row["name"]), clean(row.get("description") or "")
        for opening, whole in settings.get("series", {}).items():
            if title.lower().startswith(opening.lower()):
                blurb = f"{title[len(opening):].strip()} {blurb}".strip()
                title = whole
        start, end = at(day, row["start"]), None
        if row["start"] and row.get("end"):
            end = at(day, row["end"])
            end = end if end > start else at(day + timedelta(days=1), row["end"])  # past midnight
        links = [(row.get(k) or "").strip() for k in ("tickets", "extlink")]
        # Ticket pages, including Eventbrite ones given as "more info".
        link = next((u for u in links if "eventbrite.com/" in u), links[0])
        link = link.split("?")[0] if "eventbrite.com/" in link else link
        uid = f"{day}|{title.lower()}"
        uid = f"{uid}|{row['start']}" if uid in events else uid
        events[uid] = Event(
            source=name, uid=uid, title=title, start=start,
            end=end if end and end - start < timedelta(hours=12) else None,
            venue=settings["venue"], url=link if link.startswith("https://") else settings["page"],
            details=blurb[:300], text=blurb, about=blurb, category=settings.get("types", {}).get(kind, ""),
        )
    return list(events.values())



# Said of programs for children or teenagers, in a title or description.
FOR_KIDS = re.compile(r"\b(kids?\b(?!['’] books)|child(ren)?('s)?|bab(y|ies)|toddlers?|preschool\w*|infants?|tweens?|teens?|teenagers?|grades? \w+|story ?times?"
                      r"|crafternoon|young (readers|children)|little ones|(ages?|aged) (\d|1[0-7])\b(?! ?(and|&) (over|older)|\+| ?[-–] ?adult))", re.I)


def library_skips(title: str, settings: dict) -> bool:
    """Cancelled, or matching settings.skip (whole words)."""
    return bool(re.search(r"\bcancel", title, re.I)) or any(
        re.search(rf"(?<!\w){re.escape(w)}(?!\w)", title, re.I) for w in settings.get("skip", []))


def libcal(name: str, settings: dict, window: Window) -> list[Event]:
    """Library calendars on LibCal, through their RSS feed (the coming month).
    settings: feed, branches (branch -> place), elsewhere (words in the title ->
    place, for events held outside the library), audiences, skip_kinds, skip, types
    (their kind of event -> our category)."""
    def field(item: str, tag: str) -> str:
        found = re.search(rf"<{tag}>(.*?)</{tag}>", item, re.S)
        return html.unescape(found.group(1)).strip() if found else ""

    events = []
    for item in re.findall(r"<item>(.*?)</item>", fetch(settings["feed"]), re.S):
        title, branch = clean(field(item, "title")), clean(field(item, "libcal:campus"))
        kinds = {clean(html.unescape(k)) for k in re.findall(r"<category>(.*?)</category>", item)}
        if library_skips(title, settings) or kinds & set(settings.get("skip_kinds", [])):
            continue
        if not any(a in field(item, "libcal:audience") for a in settings["audiences"]):
            continue
        venue = next((v for word, v in settings.get("elsewhere", {}).items() if word.lower() in title.lower()), None) \
            or settings["branches"].get(branch)
        day, clock = field(item, "libcal:date"), field(item, "libcal:start")
        if not venue or not day or not clock or not window.has(date.fromisoformat(day)):
            continue  # online, or no place given
        start, end = at(date.fromisoformat(day), clock), field(item, "libcal:end")
        end = at(date.fromisoformat(day), end) if end else None
        blurb = clean(field(item, "libcal:description"))
        # "Puzzle Party (Main)": the venue already says which branch.
        title = re.sub(r"\s*\((?:[^()]*/)?(?:Main|Central|Virtual|Lamplighter|%s)(?:/Virtual)?\)$" % "|".join(
            re.escape(b.removesuffix(" Branch")) for b in settings["branches"]), "", title)
        events.append(Event(
            source=name, uid=field(item, "libcal:eventid"), title=title, start=start, end=end if end and end > start else None,
            venue=venue, url=field(item, "link"), details=blurb[:300], text=f"{' '.join(sorted(kinds))} {blurb}",
            about=field(item, "libcal:description"),
            category=next((ours for kind, ours in settings.get("types", {}).items() if kind in kinds), ""),
        ))
    return events


def assabet(name: str, settings: dict, window: Window) -> list[Event]:
    """Library calendars on Assabet Interactive: one page a month, each event
    in the page's schema.org data. settings: site, branches (words in the
    address -> place), skip, skip_rooms."""
    month, events = window.first.replace(day=1), {}
    for _ in range(settings.get("months", 2)):
        page = fetch(f"{settings['site']}/calendar/{month:%Y}-{month:%B}/".lower())
        month = (month + timedelta(days=32)).replace(day=1)
        for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S):
            item = json.loads(block, strict=False)
            if item.get("@type") != "Event" or "Cancel" in item.get("eventStatus", "") or not item.get("doorTime"):
                continue
            title = clean(html.unescape(item["name"]))
            blurb = clean(html.unescape(item.get("description") or "")).removesuffix("Learn More").strip()
            place = next(iter(item.get("location") or []), {})
            room, address = clean(place.get("name") or ""), clean(place.get("address") or "")
            day = date.fromisoformat(item["startDate"])
            if library_skips(title, settings) or FOR_KIDS.search(f"{title} {blurb}") or not window.has(day):
                continue
            if any(w.lower() in room.lower() for w in settings.get("skip_rooms", [])):
                continue
            venue = next((v for word, v in settings["branches"].items() if word.lower() in f"{room} {address}".lower()), None)
            if not venue:
                continue  # online, or no place given
            start = at(day, item["doorTime"])
            seconds = re.fullmatch(r"PT(\d+)S", item.get("duration") or "")
            events[item["url"]] = Event(
                source=name, uid=item["url"].rstrip("/").rsplit("/", 1)[-1], title=title, start=start,
                end=start + timedelta(seconds=int(seconds.group(1))) if seconds else None,
                venue=venue, url=item["url"], details=blurb[:300], text=blurb, about=blurb,
            )
    return list(events.values())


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


SOURCE_TYPES.update(
    ticketure=ticketure,
    central_square=central_square,
    libcal=libcal,
    assabet=assabet,
    aeronaut=aeronaut,
    global_arts_live=global_arts_live,
    handel_haydn=handel_haydn,
    tribe=tribe,
    passim=passim,
    sinclair=sinclair,
    american_rep=american_rep,
    lyric_stage=lyric_stage,
    boch_center=boch_center,
    somerville_city=somerville_city,
    ica=ica,
    harvard_film_archive=harvard_film_archive,
    coolidge=coolidge,
    google_showtimes=google_showtimes, google_events=google_events,
    wp_theatre=wp_theatre,
    crystal_ballroom=crystal_ballroom,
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
    bostix=bostix,
)
