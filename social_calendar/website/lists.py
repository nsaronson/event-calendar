"""Lists of picks that anyone signed in can put together and send out as a link.

Each is one item in the flags table under "_lists:<email>", apart from that
person's stars and hides, so showing a list to visitors never reads those. The
published ones also have a short entry under "_published", which says whose
each is and lets the site's owner see them all and take one down. The email is
never sent to visitors.

A pick is a show (a title at a venue) and the dates of it that are on the list
("only"). Adding an event adds just that date; naming none means every date,
later ones included. A pick keeps its own copy of the show's details, so an old
list still reads properly once its events are gone.

A pick can also be someone's own: an event that isn't on the site, typed in for
this list alone. Its key is "own:<hex>", and it never becomes a site event.
"""
from __future__ import annotations

import re
import secrets
from datetime import datetime

from ..storage.flags import name_key
from ..model import TZ

PUBLISHED = "_published"
ID = r"[0-9a-f]{12}"
LIMITS = {"title": 100, "by": 60, "intro": 2000}
NOTE, PICKS, DATES, EACH = 1000, 60, 60, 20  # well within DynamoDB's 400 KB an item


class Missing(Exception):
    """No such list, or it's someone else's."""


def shelf(user: str) -> str:
    """Where one person's lists are kept."""
    return f"_lists:{user}"


def venue_name(venue: str) -> str:
    return venue.split(",")[0].strip()


def show_key(event: dict) -> str:
    """Same as seriesKey in site/js/filters.js."""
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


def own_details(typed) -> dict:
    """An event typed in for a list: a title and place, and a date, time and link if there are any."""
    typed = typed if isinstance(typed, dict) else {}
    title, venue = text(typed.get("title", ""), 120, "title"), text(typed.get("venue", ""), 200, "place")
    day, clock, url = (text(typed.get(k, ""), 500, what) for k, what in (("date", "date"), ("time", "time"), ("url", "link")))
    if not title or not venue:
        raise ValueError("say what it is and where")
    if clock and not day:
        raise ValueError("a time needs a date too")
    if url and not re.fullmatch(r"https?://[^\s/]+\S*", url, re.I):
        raise ValueError("the link should start with https://")
    try:
        start = datetime.strptime(day, "%Y-%m-%d").date().isoformat() if day else ""
        if clock:
            start = datetime.strptime(f"{start} {clock}", "%Y-%m-%d %H:%M").replace(tzinfo=TZ).isoformat()
    except ValueError:
        raise ValueError("check the date and time") from None
    return {"title": title, "venue": venue, "url": url, "category": "", "event": "", "first": start, "last": start}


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
        pick = next((p for p in found["picks"] if same(p, key)), None)
        if pick is None:
            if len(found["picks"]) >= PICKS:
                raise ValueError(f"a list can hold {PICKS} picks")
            found["picks"].append({"key": key, "note": "", "only": [event["id"]], **snapshot(key, stored, [event["id"]])})
        elif pick["only"] and event["id"] not in pick["only"]:  # none named means every date, so it's there already
            if len(pick["only"]) >= DATES:
                raise ValueError(f"pick up to {DATES} dates, or all of them")
            only = [*pick["only"], event["id"]]
            pick.update(snapshot(pick["key"], stored, only), only=only)
    if "own" in change:
        details = own_details(change["own"])
        if "key" in change["own"]:
            pick = next((p for p in found["picks"] if p.get("own") and same(p, change["own"]["key"])), None)
            if pick is None:
                raise ValueError("that isn't on the list any more")
            pick.update(details)
        elif len(found["picks"]) >= PICKS:
            raise ValueError(f"a list can hold {PICKS} picks")
        else:
            found["picks"].append({"key": f"own:{secrets.token_hex(6)}", "own": True, "note": "", "only": [], **details})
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
        if found["public"] and found.get("blocked"):
            raise ValueError("this list was taken down by the site's owner, so it can't be published")
        if found["public"] and not found["picks"]:
            raise ValueError("add something to the list first")
    return found


def shown(list_id: str, item: dict) -> dict:
    return {"id": list_id, **{k: item.get(k, "") for k in ("title", "by", "intro", "updated")},
            "picks": item.get("picks", [])}


def mine(flags, user: str) -> list[dict]:
    """Newest first."""
    found = [{**shown(key, item), "public": bool(item.get("public")), "blocked": bool(item.get("blocked")), "created": item["created"]}
             for key, item in flags.for_user(shelf(user)).items()]
    return sorted(found, key=lambda i: i["created"], reverse=True)


def public(flags, list_id: str) -> dict | None:
    """What anyone with the link sees; nothing for a draft."""
    entry = flags.one(PUBLISHED, list_id)
    item = flags.one(shelf(entry["owner"]), list_id) if entry else None
    return shown(list_id, item) if item and item.get("public") else None


def published(flags) -> list[dict]:
    """Every published or taken-down list, newest first, for the site's owner."""
    found = [{"id": key, **entry} for key, entry in flags.for_user(PUBLISHED).items()]
    return sorted(found, key=lambda i: i["at"], reverse=True)


def announce(flags, user: str, list_id: str, item: dict, at: str) -> None:
    """Keep the list's entry under "_published" in line with it."""
    if item.get("public") or item.get("blocked"):
        flags.change(PUBLISHED, list_id, lambda now: {"at": at, **(now or {}), "owner": user, "title": item["title"],
                                                      "by": item.get("by", ""), "blocked": bool(item.get("blocked"))})
    else:
        flags.put(PUBLISHED, list_id, None)


def create(flags, user: str, by: str, data: dict, events, now: datetime) -> str:
    if len(flags.for_user(shelf(user))) >= EACH:
        raise ValueError(f"you have {EACH} lists; delete an old one first")
    at = now.isoformat(timespec="seconds")
    blank = {"by": by, "title": "", "intro": "", "picks": [], "public": False, "created": at, "updated": at}
    item = edited(blank, {k: v for k, v in data.items() if k in ("title", "by", "intro", "add")}, events)
    list_id = secrets.token_hex(6)
    flags.put(shelf(user), list_id, item)
    return list_id


def change(flags, user: str, list_id: str, data: dict, events, now: datetime) -> None:
    at = now.isoformat(timespec="seconds")

    def edit(current: dict | None) -> dict:
        if not current:
            raise Missing
        return {**edited(current, data, events), "updated": at}
    item = flags.change(shelf(user), list_id, edit)
    if item.get("public") or "public" in data:
        announce(flags, user, list_id, item, at)


def delete(flags, user: str, list_id: str) -> None:
    if flags.one(shelf(user), list_id) is None:
        raise Missing
    flags.put(shelf(user), list_id, None)
    flags.put(PUBLISHED, list_id, None)


def block(flags, list_id: str, blocked: bool) -> None:
    """Take a list down. Its maker keeps it as a draft, but can't publish it unless it's unblocked."""
    entry = flags.one(PUBLISHED, list_id)
    if entry is None:
        raise Missing

    def edit(current: dict | None) -> dict:
        if not current:
            raise Missing
        return {**current, "public": False, "blocked": blocked}
    announce(flags, entry["owner"], list_id, flags.change(shelf(entry["owner"]), list_id, edit), entry["at"])
