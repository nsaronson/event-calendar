"""Categories corrected by hand on the website.

A correction is for a show: its title at its venue, so it covers every date,
now and later. Kept in the flags table under "_site" as "tag:<show>", and
applied whenever events are saved (events.to_item).
"""
from __future__ import annotations

from datetime import datetime

from ..storage.flags import name_key

SITE = "_site"


def show_key(title: str, venue: str) -> str:
    return name_key(f"{title}|{venue.split(',')[0]}")[:200]


def load(flags) -> dict[str, str]:
    return {k.split(":", 1)[1]: v["category"] for k, v in flags.for_user(SITE).items() if k.startswith("tag:")}


def correct(store, flags, config: dict, event_id: str, category: str, user: str, now: datetime) -> list[str]:
    """Set the category of a show on all its saved dates; "" goes back to the
    automatic one. Returns the ids of the dates."""
    saved = store.load()
    if event_id not in saved:
        raise LookupError("no such event")
    picked = saved[event_id]
    key = show_key(picked["title"], picked["venue"])
    flags.put(SITE, f"tag:{key}", {"category": category, "title": picked["title"], "by": user,
                                   "at": now.isoformat(timespec="seconds")} if category else None)
    same = [e for e in saved.values() if show_key(e["title"], e["venue"]) == key]
    changed = []
    for e in same:
        automatic = e.get("auto_category") or e["category"]
        shown = category or automatic
        if shown not in config["categories"]:
            shown = "other"
        changed.append({**e, "category": shown, "category_name": config["categories"][shown]["name"],
                        "auto_category": automatic if category else None})
    store.write(changed)
    return [e["id"] for e in same]
