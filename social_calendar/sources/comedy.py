"""Comedy clubs, and the Wilbur and Chevalier, which share a website system."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta

from ..collecting.fetching import fetch
from ..model import TZ, Event
from .helpers import Window, clean, fetch_all, parse_time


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
