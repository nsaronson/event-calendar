"""The website's API, run as a Lambda behind a function URL (and locally by scripts/serve.py).

GET  /api/config          sign-in settings (no sign-in needed)
GET  /api/events          upcoming events, plus my flags
PUT  /api/flags/<id>      change my flags on one event: {"star": true} etc.
GET  /api/history         events I marked "going", including past ones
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

PUBLIC_FIELDS = (
    "id", "title", "start", "end", "all_day", "venue", "url", "details",
    "category", "category_name", "favorite", "first_seen", "status", "source",
)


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
        mine = flags.for_user(user)
        now = datetime.now(timezone.utc)
        listed = [
            {k: e.get(k) for k in PUBLIC_FIELDS}
            for e in events.load().values()
            if is_upcoming(e, now) and (e.get("status") == "active" or e["id"] in mine)
        ]
        listed.sort(key=lambda e: e["start"])
        return reply(200, {"user": user, "events": listed, "flags": mine})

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

    if method == "GET" and path == "/api/history":
        been = [{"id": k, **f["event"]} for k, f in flags.for_user(user).items() if f.get("event")]
        return reply(200, {"events": sorted(been, key=lambda e: e["start"], reverse=True)})

    return reply(404, {"error": "not found"})


def handler(event, context):
    http = event["requestContext"]["http"]
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode()
    return route(http["method"], event.get("rawPath", "/"), event.get("headers") or {}, body)
