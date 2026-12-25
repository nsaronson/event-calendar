"""The saved list of events: DynamoDB on AWS, a JSON file on this computer.

Each event is one item, keyed by `id`. Rules when saving a day's results:
- New event: added, with `first_seen` set to today (this powers "new this week").
- Changed event (time, title, category...): updated; `first_seen` is kept.
- Event a working source stopped listing: marked `status = "gone"`, not deleted,
  so stars and hides attached to it survive if it comes back.
- Same show (source, start, title, venue) under a new id, as when a source is read
  from another site: it keeps the id it was first saved with, and so its stars.
- Sources that failed or were skipped: their events are left untouched.
- A source marked `partial` in config.toml misses shows that are still on: one it
  stops listing is only marked gone after PARTIAL_DAYS without it.
- A description (`about`) stays while the title does, even on a day it isn't found:
  some sites' show pages are read only now and then, and a duplicate that was
  dropped may be the one that had it. It isn't a change worth telling anyone about.
- Past events are never changed, and expire a year after they happen.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from ..website import category_fixes
from ..collecting.about import excerpt
from ..model import TZ, Event, SourceResult

LOCAL = Path(__file__).resolve().parent.parent.parent / ".data" / "events.json"
KEEP_PAST_DAYS = 365
PARTIAL_DAYS = 14
CONTENT = ("source", "title", "start", "end", "all_day", "venue", "url", "details", "category", "favorite", "geo",
           "city", "neighborhood", "price", "deal")


def to_item(event: Event, config: dict) -> dict:
    def text(value):
        return value.isoformat() if value is not None else None

    category, corrected = event.category, config.get("tags", {}).get(category_fixes.show_key(event.title, event.venue))
    if corrected in config["categories"]:
        category = corrected
    item = {
        "id": event.key,
        "source": event.source,
        "title": event.title,
        "start": text(event.start),
        "end": text(event.end) if event.end else None,
        "all_day": not event.timed,
        "venue": event.venue,
        "url": event.url,
        "details": event.details,
        "category": category,
        "category_name": config["categories"][category]["name"],
        "auto_category": event.category if corrected else None,  # what it was before being corrected
        "favorite": event.favorite,
        # "lat,lon" as text: DynamoDB would need Decimals for numbers.
        "geo": f"{event.geo[0]},{event.geo[1]}" if event.geo else None,
        "city": event.city,
        "neighborhood": event.neighborhood,
        "price": f"{event.price:g}" if event.price is not None else None,  # text, like geo
        "deal": event.deal,
        "about": event.about,
    }
    item["hash"] = fingerprint(item)
    last = event.last_day + timedelta(days=KEEP_PAST_DAYS)
    item["expires_at"] = int(datetime(last.year, last.month, last.day, tzinfo=TZ).timestamp())
    return item


def fingerprint(item: dict) -> str:
    """Tells whether what's saved needs updating. No description counts as
    nothing at all, so events without one match those saved before there were any."""
    content = {k: item[k] for k in CONTENT} | ({"about": item["about"]} if item.get("about") else {})
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()[:16]


def keep_about(item: dict, old: dict | None) -> None:
    """Carry over the description saved before (cut again, in case the rules for that changed)."""
    if old and old.get("about") and not item["about"] and old["title"] == item["title"]:
        item["about"] = excerpt(old["about"], item["title"])
        item["hash"] = fingerprint(item)


def add_abouts(store, twins: list[Event], existing: dict) -> int:
    """Save the descriptions that events got from duplicates found after they
    were saved. `existing` is what's stored now, and is kept up to date."""
    listed = {i["listing"]: i for i in existing.values() if i.get("listing")}
    changed = []
    for twin in twins:
        item = existing.get(twin.key) or listed.get(twin.key)
        if item and not item.get("about") and item["title"] == twin.title:
            item = {**item, "about": twin.about}
            changed.append({**item, "hash": fingerprint(item)})
    store.write(changed)
    existing.update({i["id"]: i for i in changed})
    return len(changed)


def is_upcoming(item: dict, now: datetime) -> bool:
    if item["all_day"]:
        last = item.get("end") or item["start"]
        return date.fromisoformat(last[:10]) >= now.astimezone(TZ).date()
    return datetime.fromisoformat(item["start"]) > now


WATCHED = ("start", "end", "title", "venue")


def same_show(item: dict) -> tuple:
    start = item["start"] if item["all_day"] else datetime.fromisoformat(item["start"]).timestamp()
    return item["source"], start, re.sub(r"\W+", " ", item["title"]).strip().casefold(), item["venue"]


def keep_ids(wanted: dict, existing: dict) -> tuple[dict, set]:
    """`wanted` with shows whose id changed put back under the id they were saved
    with (`listing` remembers the new one), and the ids matched up just now."""
    known = {i["listing"]: key for key, i in existing.items() if i.get("listing")}
    unlisted = {same_show(i): key for key, i in sorted(existing.items(), key=lambda kv: kv[1].get("status") == "active")
                if key not in wanted and i.get("listing") not in wanted}
    kept, moved = {}, set()
    for key, item in wanted.items():
        first = None
        if key not in existing:
            first = known.get(key) or unlisted.pop(same_show(item), None)
            if first and key not in known:
                moved.add(first)
        kept[first or key] = {**item, "id": first, "listing": key} if first else item
    return kept, moved


def save(store, config: dict, results: list[SourceResult], now: datetime, only: set | None = None,
         changes: list | None = None, existing: dict | None = None) -> Counter:
    """Write what the sources found. With `only`, other sources' events are left alone.

    If `changes` is a list, what changed about existing events is added to it
    (for telling people about their plans).
    """
    changes = [] if changes is None else changes
    counts = Counter()
    today = now.astimezone(TZ).date().isoformat()
    untouchable = {r.name for r in results if not r.ok}
    # `existing` lets a caller saving source by source read the store just once;
    # it's kept up to date with what this call writes.
    cached = existing
    existing = store.load() if existing is None else existing
    changed = []
    wanted = {}
    for result in results:
        for event in result.events:
            wanted[event.key] = to_item(event, config)
    wanted, moved = keep_ids(wanted, existing)

    for event_id, item in wanted.items():
        old = existing.get(event_id)
        keep_about(item, old)
        if old and old.get("missing_since"):  # a partial source lists it again
            old = {k: v for k, v in old.items() if k != "missing_since"}
            if old.get("hash") == item["hash"] and old.get("status") == "active":
                changed.append(old)
        if old is None:
            changed.append({**item, "status": "active", "first_seen": today})
            counts["added"] += 1
        elif old.get("hash") != item["hash"] or old.get("status") != "active":
            counts["back" if old.get("status") == "gone" else "updated"] += 1
            changed.append({**old, **item, "status": "active"})
            if old.get("status") == "gone":
                changes.append({"id": event_id, "kind": "back", "old": old, "new": item})
            elif event_id not in moved and any(old.get(k) != item.get(k) for k in WATCHED):
                changes.append({"id": event_id, "kind": "changed", "old": old, "new": item})
        else:
            counts["unchanged"] += 1

    for event_id, old in existing.items():
        if (
            event_id in wanted
            or old.get("status") == "gone"
            or old["source"] in untouchable
            or (only is not None and old["source"] not in only)
            or not is_upcoming(old, now)
        ):
            continue
        if config.get("sources", {}).get(old["source"], {}).get("partial"):
            since = old.get("missing_since")
            if not since:
                changed.append({**old, "missing_since": today})
            if not since or date.fromisoformat(today) - date.fromisoformat(since) < timedelta(days=PARTIAL_DAYS):
                continue
        changed.append({**old, "status": "gone", "gone_since": today})
        counts["gone"] += 1
        changes.append({"id": event_id, "kind": "gone", "old": old, "new": None})

    store.write(changed)
    if cached is not None:
        cached.update({i["id"]: i for i in changed})
    return counts


class LocalStore:
    def __init__(self, path: Path = LOCAL):
        self.path = path

    def load(self) -> dict[str, dict]:
        if not self.path.exists():
            return {}
        return {i["id"]: i for i in json.loads(self.path.read_text())}

    def signature(self) -> str:
        """Changes when the file does, even if something else wrote it."""
        return str(self.path.stat().st_mtime_ns) if self.path.exists() else ""

    def write(self, items: list[dict]) -> None:
        if not items:
            return
        everything = self.load()
        everything.update({i["id"]: i for i in items})
        now = datetime.now(TZ).timestamp()
        kept = [i for i in everything.values() if i.get("expires_at", now + 1) > now]
        self.path.parent.mkdir(exist_ok=True)
        # Write a new copy, then swap it in: the website never reads a half-written file.
        fresh = self.path.with_suffix(".tmp")
        fresh.write_text(json.dumps(sorted(kept, key=lambda i: i["start"]), indent=1))
        fresh.replace(self.path)


class DynamoStore:
    def __init__(self, table_name: str, table=None):
        if table is None:
            import boto3

            table = boto3.resource("dynamodb").Table(table_name)
        self.table = table

    def load(self) -> dict[str, dict]:
        items, query = [], {"ConsistentRead": True}  # never a list without what was just saved
        while True:
            page = self.table.scan(**query)
            items += page["Items"]
            if "LastEvaluatedKey" not in page:
                return {i["id"]: i for i in items}
            query["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def signature(self) -> str:
        return ""  # nothing else writes the table; public_events.Marked keeps track

    def write(self, items: list[dict]) -> None:
        with self.table.batch_writer() as batch:
            for item in items:
                # DynamoDB can't store None; leaving the field out means the same.
                batch.put_item(Item={k: v for k, v in item.items() if v is not None})


def get_store():
    table = os.environ.get("EVENTS_TABLE")
    return DynamoStore(table) if table else LocalStore()
