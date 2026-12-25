"""Calendars with a bit of everything: the city, the ICA, a brewery, and trivia nights around town."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from ..collecting.fetching import fetch, fetch_json
from ..model import TZ, Event
from .helpers import WEEKDAYS, Window, at, clean, fetch_all, find_typed, ld_blocks, weekly_dates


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
