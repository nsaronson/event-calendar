"""Suggestions and notes left on the site's Suggest page. No sign-in needed, so
everything is short, limited per day, and only ever shown as plain text to the
owner, in the Dashboard. Kept in the flags table under "_inbox"."""
from __future__ import annotations

import re
import secrets
from datetime import datetime

INBOX = "_inbox"
KINDS = ("venue", "event", "fix", "hello")
LIMITS = {"name": 120, "link": 500, "note": 2000, "contact": 200}
A_DAY, IN_ALL = 40, 300  # enough for real people; a flood stops here


class Full(Exception):
    pass


def read(data: dict) -> dict:
    """The parts of a message worth keeping. ValueError if there's nothing in it."""
    said = {}
    for field, limit in LIMITS.items():
        value = data.get(field) or ""
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError(f"the {field} is too long")
        said[field] = re.sub(r"[^\S\n]+", " ", "".join(c for c in value if c == "\n" or c.isprintable() or c.isspace())).strip()
    link = said["link"]
    if link and not re.match(r"[a-z][a-z0-9+.-]*:", link, re.I):
        link = f"https://{link}"
    if link and not re.fullmatch(r"https?://[^\s/]+\.[^\s/]+(/\S*)?", link, re.I):
        said["note"], link = f"{said['note']}\n{said['link']}".strip(), ""  # words, not an address: keep them as words
    said["link"] = link
    if not (said["name"] or said["note"] or link):
        raise ValueError("write something first")
    return {"kind": data.get("kind") if data.get("kind") in KINDS else "hello", **{k: v for k, v in said.items() if v}}


def add(flags, data: dict, now: datetime) -> None:
    if data.get("company"):
        return  # a field people can't see, so a robot filled it in
    message, kept = read(data), flags.for_user(INBOX)
    today = now.strftime("%Y%m%d")
    if len(kept) >= IN_ALL or sum(key.startswith(today) for key in kept) >= A_DAY:
        raise Full
    flags.put(INBOX, f"{now:%Y%m%d%H%M%S}-{secrets.token_hex(4)}", {**message, "at": now.isoformat(timespec="seconds")})


def listing(flags) -> list[dict]:
    """Newest first."""
    return [{"id": key, **item} for key, item in sorted(flags.for_user(INBOX).items(), reverse=True)]
