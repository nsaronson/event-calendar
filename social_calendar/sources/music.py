"""Concert halls, clubs and presenters."""
from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta
from urllib.parse import urlencode, urlsplit

from ..collecting.fetching import fetch, fetch_json
from ..model import TZ, Event
from .helpers import MONTHS, Window, at, calm_title, clean, fetch_all, parse_time, tidy_title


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
