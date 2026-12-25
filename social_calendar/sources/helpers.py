"""What the sources share: which dates to look at, fetching pages, and reading dates,
times, prices and titles out of them."""
from __future__ import annotations

import html
import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from ..collecting.fetching import fetch
from ..model import TZ, Event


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


def tidy_title(title: str, settings: dict) -> str:
    """Drop a source's boilerplate from titles: settings title_drop = [regex, ...]."""
    for pattern in settings.get("title_drop", []):
        title = re.sub(pattern, "", title, flags=re.I).strip(" -–:|")
    return title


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


def money(text: str) -> float | None:
    """The lowest dollar amount in a bit of text: "$25-$45" -> 25.0."""
    found = [float(x.replace(",", "")) for x in re.findall(r"\$\s*(\d[\d,]*(?:\.\d\d)?)", text)]
    return min(found) if found else None


SMALL_WORDS = {"a", "an", "and", "at", "by", "for", "in", "of", "on", "the", "to", "with"}


def calm_title(title: str) -> str:
    """"THE BAND OF GOLD" -> "The Band of Gold"; titles with any lower case stay."""
    title = re.sub(r"\s+([:,;!?]|['’]S\b)", r"\1", title)
    if title != title.upper():
        return title
    title = re.sub(r"[^\W\d_]+(?:['’][^\W\d_]+)*", lambda m: m.group(0).capitalize(), title)
    return re.sub(r"(?<=[^\W\d_,] )[^\W\d_]+", lambda m: m.group(0).lower() if m.group(0).lower() in SMALL_WORDS else m.group(0), title)
