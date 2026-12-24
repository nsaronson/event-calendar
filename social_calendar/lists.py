"""Lists of picks that someone signed in puts together and sends out as a link.

Each is one item in the flags table under "_lists", apart from anyone's stars
and hides, so showing a list to visitors never reads personal data. The
owner's email is kept on it but never sent out.

A pick is a show (a title at a venue), not one date. It may be narrowed to some
dates ("only"), and keeps its own copy of the show's details, so an old list
still reads properly once its events are gone.
"""
from __future__ import annotations

import re
import secrets
from datetime import datetime

from .flags import name_key

LISTS = "_lists"
ID = r"[0-9a-f]{12}"
LIMITS = {"title": 100, "by": 60, "intro": 2000}
NOTE, PICKS, DATES, EACH = 1000, 60, 60, 50  # well within DynamoDB's 400 KB an item


class Missing(Exception):
    """No such list, or it's someone else's."""


def venue_name(venue: str) -> str:
    return venue.split(",")[0].strip()


def show_key(event: dict) -> str:
    """Same as seriesKey in site/app.js."""
    return f"{event['title'].strip()}|{venue_name(event['venue'])}"


def text(value, limit: int, what: str, lines: bool = False) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"the {what} is too long" if isinstance(value, str) else f"the {what} should be words")
    kept = "".join(c for c in value if c.isprintable() or c.isspace())
    return kept.strip() if lines else re.sub(r"\s+", " ", kept).strip()


def snapshot(key: str, events: dict, only: list[str]) -> dict | None:
    """The show's details, and its first and last dates among those picked."""
    dates = [e for e in events.values() if name_key(show_key(e)) == name_key(key)]
    dates = sorted((e for e in dates if not only or e["id"] in only), key=lambda e: e["start"])
    if not dates:
        return None
    newest = dates[-1]
    return {"title": newest["title"].strip(), "venue": newest["venue"], "url": newest.get("url") or "",
            "category": newest.get("category") or "", "event": newest["id"],
            "first": dates[0]["start"], "last": (newest.get("end") if newest.get("all_day") else None) or newest["start"]}


def same(pick: dict, key) -> bool:
    return isinstance(key, str) and name_key(pick["key"]) == name_key(key)


def edited(current: dict, change: dict, events) -> dict:
    """The list with one change made. ValueError says what's wrong with it."""
    stored = events.load() if "add" in change or "pick" in change else {}
    found = {**current, "picks": [dict(p) for p in current.get("picks", [])]}
    for field, limit in LIMITS.items():
        if field in change:
            found[field] = text(change[field], limit, {"by": "name"}.get(field, field), lines=field == "intro")
    if not found.get("title"):
        raise ValueError("give the list a title")
    if "add" in change:
        event = stored.get(change["add"]) if isinstance(change["add"], str) else None
        if event is None:
            raise ValueError("that event is no longer listed")
        key = show_key(event)
        if not any(same(p, key) for p in found["picks"]):
            if len(found["picks"]) >= PICKS:
                raise ValueError(f"a list can hold {PICKS} picks")
            found["picks"].append({"key": key, "note": "", "only": [], **snapshot(key, stored, [])})
    if "remove" in change:
        found["picks"] = [p for p in found["picks"] if not same(p, change["remove"])]
    if "pick" in change:
        wanted = change["pick"] if isinstance(change["pick"], dict) else {}
        pick = next((p for p in found["picks"] if same(p, wanted.get("key"))), None)
        if pick is None:
            raise ValueError("that isn't on the list any more")
        if "note" in wanted:
            pick["note"] = text(wanted["note"], NOTE, "note", lines=True)
        if "only" in wanted:
            only = wanted["only"]
            if not isinstance(only, list) or len(only) > DATES or not all(
                    isinstance(i, str) and re.fullmatch(r"[0-9a-f]{40}", i) for i in only):
                raise ValueError(f"pick up to {DATES} dates, or all of them")
            details = snapshot(pick["key"], stored, only)
            if details is None:
                raise ValueError("those dates are no longer listed")
            pick.update(details, only=only)
    if "order" in change:
        order = change["order"]
        if not isinstance(order, list) or not all(isinstance(k, str) for k in order):
            raise ValueError("the order should be a list of shows")
        place = {name_key(k): i for i, k in enumerate(order)}
        found["picks"].sort(key=lambda p: place.get(name_key(p["key"]), len(place)))  # anything unmentioned goes last
    if "public" in change:
        found["public"] = change["public"] is True
        if found["public"] and not found["picks"]:
            raise ValueError("add something to the list first")
    return found


def shown(list_id: str, item: dict) -> dict:
    return {"id": list_id, **{k: item.get(k, "") for k in ("title", "by", "intro", "updated")},
            "picks": item.get("picks", [])}


def mine(flags, user: str) -> list[dict]:
    """Newest first."""
    found = [{**shown(key, item), "public": bool(item.get("public")), "created": item["created"]}
             for key, item in flags.for_user(LISTS).items() if item["owner"] == user]
    return sorted(found, key=lambda i: i["created"], reverse=True)


def public(flags, list_id: str, allowed) -> dict | None:
    """What anyone with the link sees: nothing for a draft, or once its owner can't sign in."""
    item = flags.for_user(LISTS).get(list_id)
    return shown(list_id, item) if item and item.get("public") and allowed(item["owner"]) else None


def create(flags, user: str, by: str, data: dict, events, now: datetime) -> str:
    if len(mine(flags, user)) >= EACH:
        raise ValueError(f"you have {EACH} lists; delete an old one first")
    at = now.isoformat(timespec="seconds")
    blank = {"owner": user, "by": by, "title": "", "intro": "", "picks": [], "public": False, "created": at, "updated": at}
    item = edited(blank, {k: v for k, v in data.items() if k in ("title", "by", "intro", "add")}, events)
    list_id = secrets.token_hex(6)
    flags.put(LISTS, list_id, item)
    return list_id


def change(flags, user: str, list_id: str, data: dict, events, now: datetime) -> None:
    def edit(current: dict | None) -> dict:
        if not current or current["owner"] != user:
            raise Missing
        return {**edited(current, data, events), "updated": now.isoformat(timespec="seconds")}
    flags.change(LISTS, list_id, edit)


def delete(flags, user: str, list_id: str) -> None:
    def edit(current: dict | None) -> None:
        if not current or current["owner"] != user:
            raise Missing
    flags.change(LISTS, list_id, edit)
