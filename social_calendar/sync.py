"""Make the Google calendars match what the sources returned.

Rules:
- A source that failed or was skipped keeps the events it already has.
- An event you delete by hand stays deleted.
- Past events are never touched.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from datetime import date, datetime

from .google import Conflict, Gone
from .model import Event, SourceResult


def to_google(event: Event, config: dict) -> dict:
    category = config["categories"][event.category]["name"]
    tags = [f"#{category.lower().replace(' ', '')}"]
    if event.favorite:
        tags.append("#favorite")
    lines = [event.details, event.url, " ".join(tags)]
    if not event.timed:
        lines.insert(0, "Start time not announced yet")

    def when(value):
        if isinstance(value, datetime):
            return {"dateTime": value.isoformat(), "timeZone": "America/New_York"}
        return {"date": value.isoformat()}

    body = {
        "id": event.google_id,
        "status": "confirmed",
        "summary": ("⭐ " if event.favorite else "") + event.title,
        "location": event.venue,
        "description": "\n".join(line for line in lines if line),
        "start": when(event.start),
        "end": when(event.default_end()),
        "transparency": "transparent",  # doesn't mark you as busy
        "reminders": {"useDefault": False},
        "source": {"title": event.venue.split(",")[0], "url": event.url},
    }
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]
    body["extendedProperties"] = {"private": {"source": event.source, "hash": digest}}
    return body


def private(item: dict) -> dict:
    return item.get("extendedProperties", {}).get("private", {})


def is_upcoming(item: dict, now: datetime) -> bool:
    start = item.get("start", {})
    if "dateTime" in start:
        return datetime.fromisoformat(start["dateTime"].replace("Z", "+00:00")) > now
    if "date" in start:
        return date.fromisoformat(start["date"]) > now.date()
    return False


def sync(api, store, config: dict, results: list[SourceResult], now: datetime) -> Counter:
    counts = Counter()
    untouchable = {r.name for r in results if not r.ok}
    wanted = defaultdict(dict)
    for result in results:
        for event in result.events:
            wanted[event.category][event.google_id] = to_google(event, config)

    calendars = store.read("calendars") or {}
    prefix = config.get("calendar_prefix", "")

    def create(key: str) -> dict:
        name = prefix + config["categories"][key]["name"]
        calendars[key] = {"id": api.create_calendar(name), "name": name}
        store.write("calendars", calendars)  # save at once so it can't be orphaned
        counts["calendars created"] += 1
        return calendars[key]

    for key in [*config["categories"], *(k for k in list(calendars) if k not in config["categories"])]:
        active = key in config["categories"]
        events = wanted.get(key, {})
        calendar = calendars.get(key)
        if calendar is None:
            if not events:
                continue
            calendar = create(key)
        try:
            existing = {i["id"]: i for i in api.events(calendar["id"], now.isoformat())}
        except Gone:  # the calendar was deleted in Google
            del calendars[key]
            store.write("calendars", calendars)
            if not events:
                continue
            calendar, existing = create(key), {}
        if active and calendar["name"] != prefix + config["categories"][key]["name"]:
            calendar["name"] = prefix + config["categories"][key]["name"]
            api.rename_calendar(calendar["id"], calendar["name"])
            store.write("calendars", calendars)

        for event_id, body in events.items():
            current = existing.get(event_id)
            if current is None:
                try:
                    api.insert(calendar["id"], body)
                    counts["added"] += 1
                except Conflict:  # deleted long enough ago that it isn't listed
                    counts["left deleted"] += 1
            elif current.get("status") == "cancelled":
                if private(current).get("removed"):  # we removed it, and it's back
                    api.update(calendar["id"], body)
                    counts["added"] += 1
                else:
                    counts["left deleted"] += 1
            elif private(current).get("hash") != private(body)["hash"]:
                api.update(calendar["id"], body)
                counts["updated"] += 1
            else:
                counts["unchanged"] += 1

        for event_id, item in existing.items():
            source = private(item).get("source")
            if (
                event_id in events
                or item.get("status") == "cancelled"
                or not source  # something you added yourself
                or (active and source in untouchable)
                or not is_upcoming(item, now)
            ):
                continue
            # Leave a note that we did this, so it can return if relisted.
            api.patch(
                calendar["id"],
                event_id,
                {"extendedProperties": {"private": {"removed": "1"}}},
            )
            api.delete(calendar["id"], event_id)
            counts["removed"] += 1
    return counts
