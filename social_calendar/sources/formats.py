"""Sources that work for any venue using the same ticket seller, website system or page format."""
from __future__ import annotations

import html
import os
import re
from datetime import date, datetime, timedelta
from urllib.parse import urlencode

from ..collecting.fetching import fetch, fetch_json
from ..model import TZ, Event
from .helpers import Skip, Window, at, clean, fetch_all, ld_blocks, money, parse_time, tidy_title, weekly_dates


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
