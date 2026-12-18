"""The website's API, run as a Lambda behind a function URL (and locally by scripts/serve.py).

GET  /api/config          sign-in settings (no sign-in needed)
GET  /api/events          upcoming events, plus my flags
PUT  /api/flags/<id>      change my flags on one event: {"star": true} etc.
GET  /api/history         events I marked "going", including past ones
PUT  /api/profile         change my settings; send only what changes:
                          {"address": "..."} home address ("" removes it),
                          {"hidden_venues": [...]}, {"hidden_series": [...]}
GET  /api/sources         sources and reminders added on the website, and the categories
POST /api/sources/check   {"url": ...}: can this page be collected? with a preview
POST /api/sources         add one ({"type": "jsonld" | "squarespace_events" | "weekly", ...});
                          its events are collected straight away
POST /api/reminders       {"name", "url", "note"}: a source to add by hand later
DELETE /api/sources/<id>  remove a source (its events go) or a reminder
"""
from __future__ import annotations

import base64
import json
import os
import re
from datetime import datetime, timezone

from .auth import AuthError, verify
from . import added
from .collect import load_config, run_source
from .events import get_store, is_upcoming, save
from .geo import get_places, locate
from .model import SourceResult
from .sources import Window
from .flags import get_flags, updated
from .geo import census_match

PUBLIC_FIELDS = (
    "id", "title", "start", "end", "all_day", "venue", "url", "details",
    "category", "category_name", "favorite", "first_seen", "status", "source", "geo",
)
PROFILE = "profile"  # stored alongside flags, under this id instead of an event id


def settings(profile: dict) -> dict:
    return {
        "home": profile.get("home"),
        "hidden_venues": profile.get("hidden_venues", []),
        "hidden_series": profile.get("hidden_series", []),
    }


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
    if dev_user and not os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        return dev_user  # local testing only; never honoured on AWS
    token = headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not token:
        raise AuthError("not signed in")
    allowed = {e.strip().lower() for e in os.environ.get("ALLOWED_EMAILS", "").split(",") if e.strip()}
    return verify(token, os.environ["GOOGLE_CLIENT_ID"], allowed)


def route(method: str, path: str, headers: dict, body: str, events=None, flags=None) -> dict:
    if method == "GET" and path == "/api/config":
        return reply(200, {
            "client_id": os.environ.get("GOOGLE_CLIENT_ID", ""),
            "dev": bool(os.environ.get("DEV_USER")) and not os.environ.get("AWS_LAMBDA_FUNCTION_NAME"),
        })
    try:
        user = signed_in_user({k.lower(): v for k, v in headers.items()})
    except AuthError as error:
        return reply(401, {"error": str(error)})
    events = events or get_store()
    flags = flags or get_flags()

    if method == "GET" and path == "/api/events":
        profile, mine = split_profile(flags.for_user(user))
        now = datetime.now(timezone.utc)
        listed = [
            {k: e.get(k) for k in PUBLIC_FIELDS}
            for e in events.load().values()
            if is_upcoming(e, now) and (e.get("status") == "active" or e["id"] in mine)
        ]
        listed.sort(key=lambda e: e["start"])
        return reply(200, {"user": user, "events": listed, "flags": mine, **settings(profile)})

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
        flag = updated(flags.for_user(user).get(event_id), change, event)
        flags.put(user, event_id, flag)
        return reply(200, {"id": event_id, "flag": flag or {}})

    if method == "PUT" and path == "/api/profile":
        try:
            change = json.loads(body or "{}")
            assert isinstance(change, dict)
        except (ValueError, AssertionError):
            return reply(400, {"error": "expected a JSON object"})
        profile, _ = split_profile(flags.for_user(user))
        for key in ("hidden_venues", "hidden_series"):
            if key in change:
                names = change[key]
                if not isinstance(names, list) or len(names) > 1000:
                    return reply(400, {"error": f"{key} must be a list"})
                profile[key] = sorted({str(n)[:200] for n in names if str(n).strip()})
        if "address" in change:
            address = str(change["address"] or "").strip()[:200]
            if not address:
                profile.pop("home", None)
            else:
                try:
                    found = census_match(address)
                except Exception:
                    return reply(502, {"error": "the address lookup service didn't respond; try again"})
                if not found:
                    return reply(400, {"error": "couldn't find that address; include the street number and town"})
                profile["home"] = {"address": address, "matched": found["matched"],
                                   "geo": f"{found['lat']},{found['lon']}"}
        profile = {k: v for k, v in profile.items() if v}
        flags.put(user, PROFILE, profile or None)
        return reply(200, settings(profile))

    if path == "/api/sources" or path.startswith(("/api/sources/", "/api/reminders")):
        return sources_route(method, path, body, user, events, flags)

    if method == "GET" and path == "/api/history":
        _, mine = split_profile(flags.for_user(user))
        been = [{"id": k, **f["event"]} for k, f in mine.items() if f.get("event")]
        return reply(200, {"events": sorted(been, key=lambda e: e["start"], reverse=True)})

    return reply(404, {"error": "not found"})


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
