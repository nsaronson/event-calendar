"""Load the config, run every source, then filter and categorise the results."""
from __future__ import annotations

import re
import tomllib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from .model import Event, SourceResult
from .sources import SOURCE_TYPES, Skip, Window

CONFIG = Path(__file__).resolve().parent.parent / "config.toml"


def load_config(path: Path = CONFIG) -> dict:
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
    if problems:
        raise ValueError("config.toml: " + "; ".join(problems))
    return config


def mentions(text: str, phrases: list[str]) -> int:
    return sum(len(re.findall(rf"(?<!\w){re.escape(p)}(?!\w)", text, re.I)) for p in phrases)


def categorise(event: Event, source: dict, config: dict) -> str:
    for rule in config.get("overrides", []):
        if mentions(event.title, [rule["match"]]):
            return rule["category"]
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
    if config.get("hide_unknown_times", True):
        # Multi-day runs (a two-week Broadway engagement) are all-day on purpose.
        found = [e for e in found if e.timed or e.end is not None]
    excluded = config.get("exclude", []) + source.get("exclude", [])
    kept = [e for e in found if not mentions(e.title, excluded)]
    for event in kept:
        event.category = categorise(event, source, config)
        event.favorite = bool(
            source.get("favorite") or mentions(event.title, config.get("favorites", []))
        )
    return SourceResult(name, events=sorted(kept, key=lambda e: (e.day, str(e.start), e.title)))


def collect(config: dict, now: datetime) -> list[SourceResult]:
    window = Window(now, config["horizon_days"])
    with ThreadPoolExecutor(max_workers=6) as pool:
        return list(pool.map(lambda n: run_source(n, config, window), config["sources"]))
