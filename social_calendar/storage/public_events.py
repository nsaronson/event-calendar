"""The list everyone gets, made once and kept ready to send, so that a visit doesn't
read the whole events table.

It's kept compressed in the flags table, under names no account can have: "_list" is
the events anyone can see, and "_unlisted" the upcoming ones their venue stopped
listing (someone may have saved one). Nothing about any person goes into either:
build() is only given events and categories.

Each list carries the version it was made for, which changes whenever
- events are written: every write goes through Marked, which puts down a new mark
  before and after, so a list made while a write was under way never counts;
- config.toml's categories or this file change, which come with a deploy.

A list with any other version, a damaged or half-written one, or none at all, is made
again by whoever asks first, just as every list was before. So nothing here has to
succeed for the site to be right; it only makes it quicker. The daily sync makes one when it ends.

Events go on ending after a list is made. The page leaves those out (stillOn in site/js/loading.js).
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from functools import cache
from pathlib import Path

from .events import is_upcoming

PUBLIC_FIELDS = (
    "id", "title", "start", "end", "all_day", "venue", "url", "details",
    "category", "category_name", "favorite", "first_seen", "status", "source", "geo",
    "city", "neighborhood", "price", "deal", "auto_category",
)
ABOUT = "about"  # the description; sent only for events that have one
LIST, UNLISTED, MARK = "_list", "_unlisted", "_events"
PIECE = 350_000  # characters; DynamoDB takes items up to 400 KB
OLDEST = timedelta(hours=30)  # made again after this even if nothing changed: a sync is due every day


def listing(stored, categories: dict, wanted) -> dict:
    """The upcoming events among `stored` that wanted(e) accepts, and what's needed to show them."""
    now = datetime.now(timezone.utc)
    listed = [
        {k: e.get(k) for k in PUBLIC_FIELDS} | ({ABOUT: e[ABOUT]} if e.get(ABOUT) else {})
        for e in stored
        if is_upcoming(e, now) and wanted(e)
    ]
    # The day each source was first collected: what it had then isn't "new",
    # it's just the source being added. (Past events are kept a year, so
    # this survives the first batch of events ending.)
    started = {}
    for e in stored:
        if e.get("first_seen") and e.get("source"):
            started[e["source"]] = min(started.get(e["source"], "9999"), e["first_seen"])
    listed.sort(key=lambda e: e["start"])
    for e in listed:  # saved under a category since removed from config.toml
        if e["category"] not in categories and "other" in categories:
            e["category"], e["category_name"] = "other", categories["other"]["name"]
    return {"events": listed, "categories": categories, "source_started": started}


def is_active(e: dict) -> bool:
    return e.get("status") == "active"


def public_listing(stored, categories: dict) -> dict:
    found = listing(stored, categories, is_active)
    for e in found["events"]:
        del e["favorite"]  # my picks in config.toml
    return found


class Marked:
    """The events store, noting that events changed around everything written to it."""

    def __init__(self, store, shelf):
        self.store, self.shelf = store, shelf

    def load(self) -> dict[str, dict]:
        return self.store.load()

    def signature(self) -> str:
        return self.store.signature()

    def write(self, items: list[dict]) -> None:
        if not items:
            return
        self.mark()
        try:
            self.store.write(items)
        finally:  # part of it may have been saved
            self.mark()

    def mark(self) -> None:
        self.shelf.put(MARK, "mark", {"at": uuid.uuid4().hex})


@cache
def code() -> str:
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def version(events, shelf, categories: dict) -> str:
    """What a list made now would be called."""
    mark = (shelf.one(MARK, "mark") or {}).get("at", "")
    # The order of the categories is the order they're shown in, so it counts.
    return hashlib.sha256(json.dumps([mark, events.signature(), categories, code()]).encode()).hexdigest()[:16]


def pack(data: dict) -> str:
    """Compressed, as text: what a Lambda sends for a compressed answer."""
    plain = json.dumps(data, default=str, ensure_ascii=False, separators=(",", ":")).encode()
    return base64.b64encode(gzip.compress(plain, mtime=0)).decode()


def unpack(text: str) -> str:
    return gzip.decompress(base64.b64decode(text)).decode()


def keep(shelf, name: str, made_for: str, text: str) -> None:
    pieces = [text[i:i + PIECE] for i in range(0, len(text), PIECE)]
    label = {"version": made_for, "pieces": len(pieces), "check": hashlib.sha256(text.encode()).hexdigest(),
             "made": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    # Pieces left over from a longer list stay (the sync may not delete), and are ignored.
    for i, piece in enumerate(pieces):
        shelf.put(name, f"{i:02d}", {**label, "data": piece})


def kept(shelf, name: str) -> tuple[str, str] | None:
    """(version, text) of the list that's stored, if it's whole and not too old."""
    try:
        items = shelf.for_user(name)
        first = items["00"]
        pieces = [items[f"{i:02d}"] for i in range(int(first["pieces"]))]
        text = "".join(p["data"] for p in pieces)
        whole = all(p["version"] == first["version"] for p in pieces) and hashlib.sha256(text.encode()).hexdigest() == first["check"]
        if whole and datetime.now(timezone.utc) - datetime.fromisoformat(first["made"]) < OLDEST:
            return first["version"], text
    except (KeyError, ValueError, TypeError, AttributeError):
        pass  # none yet, or damaged
    return None


def build(events, shelf, categories: dict) -> dict[str, tuple[str, str]]:
    """Read every event, and store both lists. {name: (version, text)}."""
    made_for = version(events, shelf, categories)  # before reading: a change meanwhile makes this list out of date
    stored = events.load().values()
    unlisted = listing(stored, categories, lambda e: not is_active(e))["events"]
    made = {LIST: (made_for, pack({"version": made_for, **public_listing(stored, categories)})),
            UNLISTED: (made_for, pack({"events": unlisted}))}
    for name, (_, text) in made.items():
        try:
            keep(shelf, name, made_for, text)
        except Exception as error:  # still good to send; the next visit makes it again
            print(f"warning: couldn't store {name}: {type(error).__name__}: {error}")
    return made


def ready(events, shelf, categories: dict, name: str = LIST, asked: str = "") -> tuple[str, str]:
    """(version, text) of an up-to-date list, made now if need be. A list of the version
    `asked` for is what the page wants, even if events changed again since."""
    found = kept(shelf, name)
    if found and (found[0] == asked or found[0] == version(events, shelf, categories)):
        return found
    return build(events, shelf, categories)[name]


def event(events, shelf, categories: dict, event_id: str) -> dict | None:
    """One event, without reading them all unless it has ended."""
    try:
        for name in (LIST, UNLISTED):
            for e in json.loads(unpack(ready(events, shelf, categories, name)[1]))["events"]:
                if e["id"] == event_id:
                    return e
    except Exception as error:
        print(f"warning: couldn't use the stored list: {type(error).__name__}: {error}")
    return events.load().get(event_id)
