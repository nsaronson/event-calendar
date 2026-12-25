"""Venues whose own sites can't be read, as Google lists them, through SerpApi."""
from __future__ import annotations

import os
import re
from datetime import date, datetime, timedelta
from urllib.parse import urlencode

from ..collecting.fetching import fetch_json
from ..model import Event
from .helpers import Skip, Window, at, clean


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
