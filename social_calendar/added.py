"""Sources and reminders added from the website.

Kept in the flags table under a shared "_site" user, so they need no new
storage. Only three kinds of source can be added this way, because they need
no site-specific code:

- jsonld              any page with schema.org Event data
- squarespace_events  a Squarespace events page
- weekly              something on the same night every week

Anything else is saved as a reminder to add by hand later.
"""
from __future__ import annotations

import ipaddress
import re
import secrets
import socket
import urllib.error
import urllib.request
import urllib.robotparser
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

from .http import USER_AGENT
from .sources import WEEKDAYS, Window, clean, parse_jsonld, parse_squarespace

SITE = "_site"  # the shared "user" these are stored under
KINDS = ("jsonld", "squarespace_events", "weekly")
ROBOTS_NAME = "social-calendar"


class Unsafe(ValueError):
    """The address isn't a public web page we're willing to fetch."""


# ------------------------------------------------------------ safe fetching

def check_address(url: str) -> None:
    parts = urlparse(url)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise Unsafe("use a full web address starting with https://")
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80))
    except socket.gaierror:
        raise Unsafe("that website couldn't be found") from None
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if not address.is_global:
            raise Unsafe("that address isn't a public website")


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_address(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_CheckedRedirects)


def safe_fetch(url: str, limit: int = 3_000_000) -> tuple[str, str]:
    """Fetch a public page once, quickly. Returns (final address, text)."""
    check_address(url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with _opener.open(request, timeout=12) as response:
        return response.geturl(), response.read(limit).decode("utf-8", "replace")


def robots_allow(url: str) -> bool:
    robots = urljoin(url, "/robots.txt")
    try:
        _, text = safe_fetch(robots, limit=500_000)
    except urllib.error.HTTPError as error:
        return error.code >= 500 or error.code in (404, 410)  # none published: allowed
    except (urllib.error.URLError, TimeoutError):
        return True
    parser = urllib.robotparser.RobotFileParser()
    parser.parse(text.splitlines())
    return parser.can_fetch(ROBOTS_NAME, url)


# ------------------------------------------------------------------- checks

def page_name(page: str) -> str:
    for pattern in (r'<meta property="og:site_name" content="([^"]+)"', r"<title>(.*?)</title>"):
        found = re.search(pattern, page, re.S | re.I)
        if found:
            return re.split(r"\s+[|–—-]\s+", clean(found.group(1)))[0][:80]
    return ""


def check(url: str, now: datetime | None = None) -> dict:
    """What, if anything, we could collect from this page."""
    now = now or datetime.now(timezone.utc)
    url = url.strip()
    if not robots_allow(url):
        return {"ok": False, "url": url, "reason": "the site's robots.txt asks automated tools not to read this page"}
    try:
        final, page = safe_fetch(url)
    except urllib.error.HTTPError as error:
        return {"ok": False, "url": url, "reason": f"the page answered with an error ({error.code})"}
    except (urllib.error.URLError, TimeoutError, OSError):
        return {"ok": False, "url": url, "reason": "the page didn't load"}
    name = page_name(page)
    settings = {"url": final, "venue": name}
    window = Window(now, 120)
    kind, found = None, []
    if "eventlist-event" in page:
        kind, found = "squarespace_events", parse_squarespace("check", settings, page, window)
    if not found:
        try:
            found = [e for e in parse_jsonld("check", settings, page) if e.upcoming(now)]
            kind = "jsonld" if found else None
        except (KeyError, TypeError, ValueError):
            found = []
    if not found:
        return {"ok": False, "url": final, "name": name, "reason": (
            "no event listings in a format this app reads on its own; save it as a reminder "
            "and it can be added by hand")}
    found.sort(key=lambda e: e.start.isoformat())
    return {
        "ok": True, "url": final, "name": name, "type": kind, "count": len(found),
        "sample": [{"title": e.title, "start": e.start.isoformat()} for e in found[:5]],
    }


# ------------------------------------------------------------------ storage

def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "source"


def listing(flags) -> dict:
    items = flags.for_user(SITE)
    sources = [{"id": k, **v} for k, v in items.items() if k.startswith("source:")]
    reminders = [{"id": k, **v} for k, v in items.items() if k.startswith("reminder:")]
    sources.sort(key=lambda x: x.get("name", ""))
    reminders.sort(key=lambda x: x.get("added_at", ""))
    return {"sources": sources, "reminders": reminders}


def add_source(flags, config: dict, data: dict, user: str, now: datetime) -> tuple[str, dict]:
    """Validate and store a source; returns (source name, settings)."""
    kind = data.get("type")
    if kind not in KINDS:
        raise ValueError("unknown kind of source")
    category = data.get("category")
    if category not in config["categories"]:
        raise ValueError("pick a category")
    name = clean(str(data.get("name") or ""))[:80]
    venue = clean(str(data.get("venue") or ""))[:200]
    url = str(data.get("url") or "").strip()[:500]
    if not (name and venue):
        raise ValueError("a name and a venue (with its address) are needed")
    check_address(url)
    item = {"type": kind, "name": name, "venue": venue, "url": url, "category": category,
            "added_by": user, "added_at": now.isoformat(timespec="seconds")}
    if kind == "weekly":
        weekday = str(data.get("weekday", "")).lower()
        clock = str(data.get("time") or "")
        if weekday not in WEEKDAYS:
            raise ValueError("pick a day of the week")
        if clock and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", clock):
            raise ValueError("time should look like 19:30")
        item.update(weekday=weekday, time=clock, title=name)
    else:
        item["classify"] = bool(data.get("classify", True))
    taken = set(config["sources"]) | {k.split(":", 1)[1] for k in flags.for_user(SITE)}
    key = base = f"web-{slug(name)}"
    n = 2
    while key in taken:
        key, n = f"{base}-{n}", n + 1
    flags.put(SITE, f"source:{key}", item)
    return key, settings_for(item)


def add_reminder(flags, data: dict, user: str, now: datetime) -> dict:
    note = str(data.get("note") or "").strip()[:1000]
    url = str(data.get("url") or "").strip()[:500]
    name = clean(str(data.get("name") or ""))[:80]
    if not (note or url or name):
        raise ValueError("write a name, a link or a note")
    item = {"name": name, "url": url, "note": note, "added_by": user,
            "added_at": now.isoformat(timespec="seconds")}
    key = f"reminder:{now:%Y%m%d}-{secrets.token_hex(3)}"
    flags.put(SITE, key, item)
    return {"id": key, **item}


def settings_for(item: dict) -> dict:
    settings = {k: item[k] for k in ("type", "url", "venue", "category") if item.get(k)}
    if item["type"] == "weekly":
        settings.update(title=item["title"], weekday=item["weekday"], horizon_days=28)
        if item.get("time"):
            settings["time"] = item["time"]
    else:
        settings["classify"] = bool(item.get("classify", True))
    return settings


def web_sources(flags, config: dict) -> dict:
    """Sources added on the website, ready to merge into config["sources"]."""
    found = {}
    for key, item in flags.for_user(SITE).items():
        if not key.startswith("source:") or item.get("type") not in KINDS:
            continue
        if item.get("category") not in config["categories"]:
            continue  # its category was removed from config.toml
        found[key.split(":", 1)[1]] = settings_for(item)
    return found
