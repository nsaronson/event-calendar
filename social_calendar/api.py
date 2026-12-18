"""The website's API, run as a Lambda behind a function URL (and locally by scripts/serve.py).

GET  /api/config          sign-in settings (no sign-in needed)
GET  /api/events          upcoming events, plus my flags
PUT  /api/flags/<id>      change my flags on one event: {"star": true} etc.
GET  /api/history         events I marked "going", including past ones
PUT  /api/profile         change my settings; send only what changes:
                          {"address": "..."} home address ("" removes it),
                          {"hidden_venues": [...]}, {"hidden_series": [...]}
"""
from __future__ import annotations

import base64
import json
import os
import re
from datetime import datetime, timezone

from .auth import AuthError, verify
from .events import get_store, is_upcoming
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

    if method == "GET" and path == "/api/history":
        _, mine = split_profile(flags.for_user(user))
        been = [{"id": k, **f["event"]} for k, f in mine.items() if f.get("event")]
        return reply(200, {"events": sorted(been, key=lambda e: e["start"], reverse=True)})

    return reply(404, {"error": "not found"})


def handler(event, context):
    http = event["requestContext"]["http"]
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode()
    return route(http["method"], event.get("rawPath", "/"), event.get("headers") or {}, body)
