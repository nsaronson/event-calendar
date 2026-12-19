"""The website's API, run as a Lambda behind a function URL (and locally by scripts/serve.py).

GET  /api/config          sign-in settings (no sign-in needed)
POST /api/session         swap a Google sign-in (1 hour) for our own 30-day login
GET  /api/feed/<t>.ics    my starred and going events as a calendar feed (the link is the key)
GET  /api/public/events   upcoming events, for anyone (no sign-in needed)
GET  /api/events          upcoming events, my flags and settings
GET  /api/health          how each source did on its last runs
PUT  /api/flags/<id>      change my flags on one event: {"star": true} etc.
GET  /api/history         events I marked "going", including past ones
PUT  /api/profile         change my settings; send only what changes:
                          {"address": "..."} home address ("" removes it),
                          {"add": {"fav_venues": "The Club"}}, or "remove"; also
                          fav_series, hidden_venues, hidden_series,
                          {"emails": bool}, {"new_feed_link": true}
GET  /api/sources         sources and reminders added on the website, and the categories
POST /api/sources/check   {"url": ...}: can this page be collected? with a preview
POST /api/sources         add one ({"type": "jsonld" | "squarespace_events" | "weekly", ...});
                          its events are collected straight away
POST /api/reminders       {"name", "url", "note"}: a source to add by hand later
DELETE /api/sources/<id>  remove a source (its events go) or a reminder
"""
from __future__ import annotations

import base64
import copy
import json
import os
import re
from datetime import datetime, timedelta, timezone

from . import auth, health, ics
from .auth import AuthError
from . import added
from .collect import load_config as read_config, run_source
from .events import get_store, is_upcoming, save
from .geo import get_places, locate
from .model import SourceResult
from .sources import Window
from .flags import get_flags, name_key, updated
from .geo import census_match

PUBLIC_FIELDS = (
    "id", "title", "start", "end", "all_day", "venue", "url", "details",
    "category", "category_name", "favorite", "first_seen", "status", "source", "geo",
    "city", "neighborhood", "price", "deal",
)
_last_good: dict = {}


def load_config() -> dict:
    """config.toml for showing pages. A setting this server can't use (a source
    type newer than its code, or a half-saved file) must never blank the site."""
    try:
        config = read_config(strict=False)
        _last_good["config"] = copy.deepcopy(config)
        return config
    except (ValueError, KeyError):
        if "config" in _last_good:
            return copy.deepcopy(_last_good["config"])
        raise


PUBLIC_SECONDS = 600
NAME_LISTS = ("fav_venues", "fav_series", "hidden_venues", "hidden_series")
PROFILE = "profile"  # stored alongside flags, under this id instead of an event id


def settings(profile: dict, user: str) -> dict:
    return {
        "home": profile.get("home"),
        "hidden_venues": profile.get("hidden_venues", []),
        "hidden_series": profile.get("hidden_series", []),
        "fav_venues": profile.get("fav_venues", []),
        "fav_series": profile.get("fav_series", []),
        "emails": profile.get("emails", True),
        "feed": f"/api/feed/{auth.feed_token(user, int(profile.get('feed_version', 0)), auth.secret())}.ics",
    }


def allowed_emails() -> set[str]:
    return {e.strip().lower() for e in os.environ.get("ALLOWED_EMAILS", "").split(",") if e.strip()}


def on_aws() -> bool:
    return bool(os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))


def split_profile(mine: dict) -> tuple[dict, dict]:
    mine = dict(mine)
    return mine.pop(PROFILE, {}), mine


def reply(status: int, body) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps(body, default=str),
    }


def signed_in_user(headers: dict) -> str:
    dev_user = os.environ.get("DEV_USER")
    if dev_user and not on_aws():
        return dev_user  # local testing only; never honoured on AWS
    token = headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not token:
        raise AuthError("not signed in")
    if token.startswith("s1."):
        return auth.read_session(token, auth.secret(), allowed_emails())
    return auth.verify(token, os.environ["GOOGLE_CLIENT_ID"], allowed_emails())


def listing(events, mine: dict) -> dict:
    """Upcoming events and what's needed to show them; `mine` adds delisted ones I marked."""
    now = datetime.now(timezone.utc)
    stored = events.load().values()
    listed = [
        {k: e.get(k) for k in PUBLIC_FIELDS}
        for e in stored
        if is_upcoming(e, now) and (e.get("status") == "active" or e["id"] in mine)
    ]
    # The day each source was first collected: what it had then isn't "new",
    # it's just the source being added. (Past events are kept a year, so
    # this survives the first batch of events ending.)
    started = {}
    for e in stored:
        if e.get("first_seen") and e.get("source"):
            started[e["source"]] = min(started.get(e["source"], "9999"), e["first_seen"])
    listed.sort(key=lambda e: e["start"])
    categories = {k: {"name": c["name"], "color": c.get("color", "#8a8f98")}
                  for k, c in load_config()["categories"].items()}
    for e in listed:  # saved under a category since removed from config.toml
        if e["category"] not in categories and "other" in categories:
            e["category"], e["category_name"] = "other", categories["other"]["name"]
    return {"events": listed, "categories": categories, "source_started": started}


def public_events(events) -> dict:
    """What anyone can see. Never reads the flags table, so nothing about the
    owner can be in it. CloudFront keeps a copy for PUBLIC_SECONDS."""
    found = listing(events, {})
    for e in found["events"]:
        del e["favorite"]  # my picks in config.toml
    response = reply(200, found)
    response["headers"]["Cache-Control"] = f"public, max-age=60, s-maxage={PUBLIC_SECONDS}"
    return response


def route(method: str, path: str, headers: dict, body: str, events=None, flags=None) -> dict:
    if method == "GET" and path == "/api/config":
        return reply(200, {
            "client_id": os.environ.get("GOOGLE_CLIENT_ID", ""),
            "dev": bool(os.environ.get("DEV_USER")) and not os.environ.get("AWS_LAMBDA_FUNCTION_NAME"),
        })
    events = events or get_store()
    if method == "GET" and path == "/api/public/events":
        return public_events(events)
    flags = flags or get_flags()
    found = re.fullmatch(r"/api/feed/(f1\.[A-Za-z0-9_-]+\.\d+\.[A-Za-z0-9_-]+)\.ics", path)
    if method == "GET" and found:
        return calendar_feed(found.group(1), events, flags)
    lower = {k.lower(): v for k, v in headers.items()}

    if method == "POST" and path == "/api/session":
        token = lower.get("authorization", "").removeprefix("Bearer ").strip()
        try:
            if os.environ.get("DEV_USER") and not on_aws():
                who = {"email": os.environ["DEV_USER"], "name": "Me"}
            else:
                who = auth.verify_claims(token, os.environ["GOOGLE_CLIENT_ID"], allowed_emails())
        except (AuthError, KeyError) as error:
            return reply(401, {"error": str(error) or "not signed in"})
        profile, _ = split_profile(flags.for_user(who["email"]))
        if profile.get("name") != who["name"]:
            flags.change(who["email"], PROFILE, lambda now: {**(now or {}), "name": who["name"]})
        session, expires = auth.make_session(who["email"], who["name"], auth.secret())
        return reply(200, {"session": session, "expires": expires, "user": who["email"], "name": who["name"]})

    try:
        user = signed_in_user(lower)
    except AuthError as error:
        return reply(401, {"error": str(error)})

    if method == "GET" and path == "/api/events":
        profile, mine = split_profile(flags.for_user(user))
        return reply(200, {"user": user, "flags": mine, **settings(profile, user), **listing(events, mine)})

    if method == "GET" and path == "/api/health":
        return reply(200, {"sources": health.overview(flags, load_config())})

    found = re.fullmatch(r"/api/flags/([0-9a-f]{40})", path)
    if method == "PUT" and found:
        event_id = found.group(1)
        event = events.load().get(event_id)
        if event is None:
            return reply(404, {"error": "no such event"})
        try:
            change = json.loads(body or "{}")
            assert isinstance(change, dict)
        except (ValueError, AssertionError):
            return reply(400, {"error": "expected a JSON object"})
        flag = flags.change(user, event_id, lambda now: updated(now, change, event))
        return reply(200, {"id": event_id, "flag": flag or {}})

    if method == "PUT" and path == "/api/profile":
        try:
            change = json.loads(body or "{}")
            assert isinstance(change, dict)
        except (ValueError, AssertionError):
            return reply(400, {"error": "expected a JSON object"})
        if any(name in change for name in NAME_LISTS):
            # An old copy of the page sends whole lists, which could undo newer changes.
            return reply(400, {"error": "this page is out of date; reload it and try again"})
        for action in ("add", "remove"):
            names = change.get(action, {})
            if not isinstance(names, dict) or not all(
                    k in NAME_LISTS and isinstance(n, str) and n.strip() for k, n in names.items()):
                return reply(400, {"error": f"{action} needs a list name and a venue or show"})
        home = None
        address = str(change.get("address") or "").strip()[:200]
        if address:
            try:
                found = census_match(address)
            except Exception:
                return reply(502, {"error": "the address lookup service didn't respond; try again"})
            if not found:
                return reply(400, {"error": "couldn't find that address; include the street number and town"})
            home = {"address": address, "matched": found["matched"], "geo": f"{found['lat']},{found['lon']}"}

        def edit(now: dict | None) -> dict | None:
            profile = dict(now or {})
            if "emails" in change:
                profile["emails"] = bool(change["emails"])
            if change.get("new_feed_link"):
                profile["feed_version"] = int(profile.get("feed_version", 0)) + 1
            for action in ("remove", "add"):
                for key, name in change.get(action, {}).items():
                    name = name.strip()[:400]
                    kept = profile.get(key, [])
                    if action == "remove":
                        kept = [n for n in kept if name_key(n) != name_key(name)]
                    elif name_key(name) not in {name_key(n) for n in kept}:
                        kept = sorted([*kept, name])
                    profile[key] = kept
            if "address" in change:
                profile["home"] = home
            return {k: v for k, v in profile.items() if v or v is False} or None

        return reply(200, settings(flags.change(user, PROFILE, edit) or {}, user))

    if path == "/api/sources" or path.startswith(("/api/sources/", "/api/reminders")):
        return sources_route(method, path, body, user, events, flags)

    if method == "GET" and path == "/api/history":
        _, mine = split_profile(flags.for_user(user))
        been = [{"id": k, **f["event"]} for k, f in mine.items() if f.get("event")]
        return reply(200, {"events": sorted(been, key=lambda e: e["start"], reverse=True)})

    return reply(404, {"error": "not found"})


def calendar_feed(token: str, events, flags) -> dict:
    """No sign-in header here (calendar apps can't send one); the signed link is the key."""
    try:
        user, version = auth.read_feed_token(token, auth.secret())
    except AuthError:
        return reply(404, {"error": "not found"})
    profile, mine = split_profile(flags.for_user(user))
    if user not in allowed_emails() and not (os.environ.get("DEV_USER") == user and not on_aws()):
        return reply(404, {"error": "not found"})
    if version != int(profile.get("feed_version", 0)):
        return reply(404, {"error": "this link was replaced; copy the new one from Settings"})
    now = datetime.now(timezone.utc)
    stored = events.load()
    wanted = []
    for event_id, flag in mine.items():
        if not (flag.get("star") or flag.get("going")):
            continue
        item = stored.get(event_id) or ({"id": event_id, **flag["event"]} if flag.get("event") else None)
        if item and item["start"][:10] >= (now - timedelta(days=60)).date().isoformat():
            wanted.append(item)
    body = ics.feed(sorted(wanted, key=lambda i: i["start"]), "Event Calendar", now)
    return {"statusCode": 200, "body": body, "headers": {
        "Content-Type": "text/calendar; charset=utf-8", "Cache-Control": "private, max-age=900"}}


def sources_route(method: str, path: str, body: str, user: str, events, flags) -> dict:
    config = load_config()
    now = datetime.now(timezone.utc)
    try:
        data = json.loads(body or "{}")
        if not isinstance(data, dict):
            raise ValueError
    except ValueError:
        return reply(400, {"error": "expected a JSON object"})

    if method == "GET" and path == "/api/sources":
        categories = [{"key": k, "name": c["name"]} for k, c in config["categories"].items()]
        return reply(200, {**added.listing(flags), "categories": categories})

    def already(url: str) -> str | None:
        """The source that already reads this page, if any."""
        def norm(u):
            return re.sub(r"^https?://(www\.)?", "", str(u or "")).rstrip("/").lower()
        every = {**added.web_sources(flags, config), **config["sources"]}
        pages = {name: [s.get("url"), *s.get("pages", [])] for name, s in every.items() if s.get("type") != "weekly"}
        return next((name for name, urls in pages.items() if norm(url) in map(norm, urls)), None)

    if method == "POST" and path == "/api/sources/check":
        try:
            found = added.check(str(data.get("url") or ""), now)
        except added.Unsafe as error:
            return reply(400, {"error": str(error)})
        duplicate = already(found["url"]) or already(str(data.get("url") or ""))
        if found["ok"] and duplicate:
            found = {**found, "ok": False, "reason": f"this page is already a source ({duplicate})"}
        return reply(200, found)

    if method == "POST" and path == "/api/sources":
        if data.get("type") != "weekly":
            try:
                found = added.check(str(data.get("url") or ""), now)
            except added.Unsafe as error:
                return reply(400, {"error": str(error)})
            if not found["ok"]:
                return reply(400, {"error": found["reason"]})
            duplicate = already(found["url"]) or already(str(data.get("url") or ""))
            if duplicate:
                return reply(400, {"error": f"this page is already a source ({duplicate})"})
            data["type"], data["url"] = found["type"], found["url"]
        try:
            key, settings = added.add_source(flags, config, data, user, now)
        except (ValueError, added.Unsafe) as error:
            return reply(400, {"error": str(error)})
        config["sources"][key] = settings
        result = run_source(key, config, Window(now, config.get("horizon_days", 270)))
        if result.ok:
            locate(result.events, config, get_places())
            save(events, config, [result], now, only={key})
        return reply(200, {"id": f"source:{key}", "collected": len(result.events), "error": result.error})

    if method == "POST" and path == "/api/reminders":
        try:
            return reply(200, added.add_reminder(flags, data, user, now))
        except ValueError as error:
            return reply(400, {"error": str(error)})

    found = re.fullmatch(r"/api/sources/((?:source|reminder):[a-z0-9-]+)", path)
    if method == "DELETE" and found:
        item_id = found.group(1)
        if item_id not in flags.for_user(added.SITE):
            return reply(404, {"error": "not found"})
        flags.put(added.SITE, item_id, None)
        if item_id.startswith("source:"):  # its upcoming events are marked gone
            key = item_id.split(":", 1)[1]
            save(events, config, [SourceResult(key, events=[])], now, only={key})
        return reply(200, {"removed": item_id})

    return reply(404, {"error": "not found"})


def handler(event, context):
    http = event["requestContext"]["http"]
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode()
    return route(http["method"], event.get("rawPath", "/"), event.get("headers") or {}, body)
