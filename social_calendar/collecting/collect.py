"""Load the config, run every source, then filter and categorise the results."""
from __future__ import annotations

import os
import time
import re
import tomllib
from concurrent.futures import ThreadPoolExecutor, as_completed

from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from . import about, fetching, prices
from ..model import Event, SourceResult
from ..sources import SOURCE_TYPES
from ..sources.helpers import Skip, Window
from ..website.posts import once

SOURCE_TYPES["once"] = once
CONFIG = Path(__file__).resolve().parent.parent.parent / "config.toml"


def load_config(path: Path = CONFIG, *, strict: bool = True) -> dict:
    """strict=False leaves out sources and overrides with problems, instead of raising."""
    config = tomllib.loads(path.read_text())
    categories = config["categories"]
    problems = []
    for name, source in config["sources"].items():
        if source.get("type") not in SOURCE_TYPES:
            problems.append(f"source '{name}' has unknown type '{source.get('type')}'")
        if source.get("category") not in categories:
            problems.append(f"source '{name}' uses unknown category '{source.get('category')}'")
    for rule in config.get("overrides", []):
        if rule["category"] not in categories:
            problems.append(f"override '{rule['match']}' uses unknown category '{rule['category']}'")
    for key, category in categories.items():
        if category.get("group") not in config.get("category_groups", {}):
            problems.append(f"category '{key}' needs a group from category_groups")
    if problems and not strict:
        config["sources"] = {k: s for k, s in config["sources"].items()
                             if s.get("type") in SOURCE_TYPES and s.get("category") in categories}
        config["overrides"] = [r for r in config.get("overrides", []) if r["category"] in categories]
        return config
    if problems:
        raise ValueError("config.toml: " + "; ".join(problems))
    return config


def category_list(config: dict) -> dict[str, dict]:
    """{key: name, color, group, group_color} in the order to show them: by group, then as in config.toml."""
    colors = config.get("category_groups", {})
    groups = list(colors)
    place = lambda c: groups.index(c["group"]) if c.get("group") in groups else len(groups)
    of_group = lambda c: colors.get(c.get("group"), "#8a8f98")
    return {k: {"name": c["name"], "color": c.get("color") or of_group(c), "group": c.get("group", ""), "group_color": of_group(c)}
            for k, c in sorted(config["categories"].items(), key=lambda kc: place(kc[1]))}


def mentions(text: str, phrases: list[str]) -> int:
    return sum(len(re.findall(rf"(?<!\w){re.escape(p)}(?!\w)", text, re.I)) for p in phrases)


# Venues post "closed" days as if they were events. The words around "closed" decide,
# so that shows like "Case Closed" or "Behind Closed Doors" stay.
MONTH_OR_DAY = r"(?:(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec|mon|tues?|wed|thu(?:rs?)?|fri|sat|sun)(?:uary|ruary|ch|il|ust|ember|ober|day|nesday|urday)?)"
DATES = rf"(?:{MONTH_OR_DAY}|st|nd|rd|th|and|[\d/.,:&\s–-])*"
CLOSED = re.compile(
    rf"^{DATES}\W*(?:"
    # "Closed", "Club closed", "We are closed", "Library will be closed"
    r"(?:(?:sorry,?\s+)?(?:the\s+)?(?:we|we['’]re|club|venue|bar|room|kitchen|taproom|theat(?:er|re)|cinema|library|museum|box office)\s+)?"
    r"(?:(?:is|are|will be)\s+)?closed(?:\W*$|"
    # "Closed for the holiday", "Closed Dec 24 & 25", "Closed at 8pm"
    rf"\W+(?:for|on|at|early|until|till|through|today|tonight|tomorrow|this|all day|due|christmas|thanksgiving|new year|\d|{MONTH_OR_DAY}\b))"
    # "Lilypad is closed for a private event"
    r"|.*\b(?:is|are|will be)\s+closed\s+(?:for|on|until|till|through|today|tonight|due)\b)", re.I)
# Other notices count only when they're the whole title, give or take a date: "Private
# Party" or "TBA" may be a real night, and "Holiday Hours: A Cabaret" is a show.
NOTICE = re.compile(
    rf"{DATES}\W*(?:"
    r"(?:(?:the\s+)?(?:we['’]re|we\s+are|club|venue|bar|taproom|library|museum)\s+(?:is\s+)?)?"
    r"clos(?:es|ing)\s+(?:early|at\s+\d[\d:]*\s*(?:[ap]\.?m)?)(?:\s+(?:today|tonight))?"
    r"|early\s+clos(?:ing|ure)"
    r"|no\s+(?:(?:live\s+)?music|shows?|events?|trivia|karaoke|comedy|open\s+mic)\s+(?:today|tonight|this\s+week)"
    r"|(?:modified|reduced|holiday)\s+hours"
    r"|private\s+(?:function|rental|buy-?out)|venue\s+(?:rental|buy-?out)"
    rf"|(?:event\s+)?placeholder)\W*{DATES}\W*", re.I)


def closure(title: str) -> bool:
    """A notice (closed, closing early, no show tonight), not something to go to."""
    title = " ".join(title.split())
    if CLOSED.search(title[:200]):  # a notice is short; a huge title would be slow
        return True
    return len(title) <= 80 and bool(NOTICE.fullmatch(title))


def categorise(event: Event, source: dict, config: dict) -> str:
    for rule in config.get("overrides", []):
        if mentions(event.title, [rule["match"]]):
            return rule["category"]
    if event.category and event.category in config["categories"]:
        return event.category  # the source knew (e.g. the ICA's own event types)
    if source.get("classify"):
        scores = {
            key: 3 * mentions(event.title, c.get("keywords", []))
            + mentions(event.text, c.get("keywords", []))
            for key, c in config["categories"].items()
        }
        best = max(scores, key=scores.get)
        if scores[best]:
            return best
    return source["category"]


def run_source(name: str, config: dict, window: Window) -> SourceResult:
    source = config["sources"][name]
    if source.get("skip_if_env") and os.environ.get(source["skip_if_env"]):
        return SourceResult(name, skipped=f"not needed: {source['skip_if_env']} is set, another source covers it")
    try:
        limit = min(window.days, source.get("horizon_days", window.days))
        found = SOURCE_TYPES[source["type"]](name, source, Window(window.now, limit))
    except Skip as reason:
        return SourceResult(name, skipped=str(reason))
    except Exception as error:  # one broken site must not stop the others
        return SourceResult(name, error=f"{type(error).__name__}: {error}")
    if source.get("horizon_days"):
        window = Window(window.now, min(window.days, source["horizon_days"]))
    found = [e for e in found if e.upcoming(window.now) and e.day <= window.last]
    if not found and not source.get("allow_empty"):
        # Treated as a failure so a site redesign can't wipe the calendar.
        return SourceResult(name, error="found no upcoming events")
    if config.get("hide_unknown_times", True) and not source.get("show_unknown_times"):
        # Multi-day runs (a two-week Broadway engagement) are all-day on purpose.
        found = [e for e in found if e.timed or e.end is not None]
    excluded = config.get("exclude", []) + source.get("exclude", [])
    kept = [e for e in found if not mentions(e.title, excluded) and not closure(e.title)]
    prices.mark(kept)
    for event in kept:
        event.category = categorise(event, source, config)
        event.favorite = bool(
            source.get("favorite") or mentions(event.title, config.get("favorites", []))
        )
    about.settle(kept)  # last: prices and categories read the details as the source gave them
    return SourceResult(name, events=sorted(kept, key=lambda e: (e.day, str(e.start), e.title)))


def timed_source(name: str, config: dict, window: Window) -> SourceResult:
    began = time.monotonic()
    result = run_source(name, config, window)
    result.seconds = time.monotonic() - began
    return result


def collect_each(config: dict, now: datetime):
    """Yield each source's result as soon as it's done (fastest first)."""
    window = Window(now, config["horizon_days"])
    fetching.reset()  # fresh robots rules and page cache each run
    # Each site still gets one request at a time (fetching.py); more workers just
    # means slow sites don't hold up the others.
    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(timed_source, n, config, window) for n in config["sources"]]
        for future in as_completed(futures):
            yield future.result()


def collect(config: dict, now: datetime) -> list[SourceResult]:
    order = list(config["sources"])
    return sorted(collect_each(config, now), key=lambda r: order.index(r.name))


# ------------------------------------------------------------ duplicates
# The same show can come from two sources (a venue's own page and Ticketmaster,
# or a bar's calendar and TriviaNearMe). Keep one copy, preferring the venue's
# own listing over a general listing site, then the source listed first.

LISTING_SITES = {"ticketmaster", "trivianearme", "google_events"}
FILLER = {"the", "a", "an", "and", "at", "with", "w", "vs", "live", "presents", "present", "tickets", "night", "show"}


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in FILLER}


def same_place(a: Event, b: Event) -> bool:
    """Close by isn't enough: Club Passim and the Comedy Studio are 350 feet apart,
    each with an open mic at 7. The names must share a word, or the address be the same."""
    named_alike = bool(words(a.venue.split(",")[0]) & words(b.venue.split(",")[0]))
    if a.geo and b.geo:
        from ..storage.places import miles

        return miles(a.geo, b.geo) < (0.15 if named_alike else 0.001)
    return named_alike


def on_eventbrite(event: Event) -> bool:
    return urlsplit(event.url).netloc.endswith("eventbrite.com")


def same_show(a: Event, b: Event) -> bool:
    # A date alone (no time or last day) can be any show that day, if the titles match.
    dated = any(not e.timed and e.end is None for e in (a, b)) and a.start != b.start
    if (a.day != b.day if dated else a.start != b.start) or not same_place(a, b):
        return False
    venue_words = words(a.venue.split(",")[0]) | words(b.venue.split(",")[0])
    if on_eventbrite(a) and on_eventbrite(b) and words(a.venue.split(",")[0]) & words(b.venue.split(",")[0]):
        return True  # one ticketed event at a time, though its two titles can differ
    x, y = words(a.title) - venue_words, words(b.title) - venue_words
    if dated and not (x and y):
        return False
    if not x or not y:  # e.g. "Trivia at X" vs "Trivia Night": the time and place already match
        return True
    return len(x & y) / len(x | y) >= 0.5 or x <= y or y <= x


def turn(result: SourceResult, config: dict) -> int:
    """Who keeps a shared event: 0 (venues' own sources) before 1 (backup = true
    in config.toml) before 2 (listing sites)."""
    source = config["sources"].get(result.name, {})
    return 2 if source.get("type") in LISTING_SITES else 1 if source.get("backup") else 0


def lends_about(twin: Event, event: Event) -> bool:
    """Whether the kept copy should get the duplicate's description. Not from a
    neighbor under another name: two open mics next door can pass for one."""
    names = [words(e.venue.split(",")[0]) for e in (twin, event)]
    return bool(event.about and not twin.about and names[0] & names[1])


def absorb_twin(twin: Event, event: Event) -> None:
    """Fill gaps in the kept copy from the duplicate being dropped."""
    twin.details = twin.details or event.details
    if lends_about(twin, event):
        twin.about = event.about
    twin.geo = twin.geo or event.geo
    twin.city = twin.city or event.city
    twin.neighborhood = twin.neighborhood or event.neighborhood
    if twin.price is None:
        twin.price = event.price
    twin.deal = twin.deal or event.deal


class Deduper:
    """merge_duplicates, one source at a time: events that duplicate one
    already kept (from another source) are dropped. Feed results in order of
    turn(), so a venue's own listing wins."""

    def __init__(self):
        self.kept: dict = {}
        self.described: list[Event] = []  # kept ones that got their description from a duplicate

    def add(self, result: SourceResult) -> int:
        if not result.ok:
            return 0
        unique, merged = [], 0
        for event in result.events:
            slot = self.kept.setdefault(event.day, [])
            twin = next((k for k in slot if k.source != event.source and same_show(k, event)), None)
            if twin:
                if lends_about(twin, event):
                    self.described.append(twin)
                absorb_twin(twin, event)
                merged += 1
            else:
                slot.append(event)
                unique.append(event)
        result.events = unique
        return merged


def merge_duplicates(results: list[SourceResult], config: dict) -> int:
    order = list(config["sources"])

    def rank(result):
        place = order.index(result.name) if result.name in order else len(order)
        return (turn(result, config), place)

    kept: dict = {}
    merged = 0
    for result in sorted((r for r in results if r.ok), key=rank):
        unique = []
        for event in result.events:
            slot = kept.setdefault(event.day, [])
            twin = next((k for k in slot if k.source != event.source and same_show(k, event)), None)
            if twin:
                absorb_twin(twin, event)
                merged += 1
            else:
                slot.append(event)
                unique.append(event)
        result.events = unique
    return merged
