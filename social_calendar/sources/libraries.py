"""Library calendars."""
from __future__ import annotations

import html
import json
import re
from datetime import date, timedelta

from ..collecting.fetching import fetch
from ..model import Event
from .helpers import Window, at, clean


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
