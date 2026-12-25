"""What a texted link shows: one small page per event and per published list.

The site's own addresses (#event/<id>) end in a part that browsers never send, so
a messaging app reading one can't tell which event it is. The Share buttons
use these pages instead. Each names the event or list in tags that messaging apps
read, then opens it on the site. Titles and lists are other people's words, so
everything is escaped.
"""
from __future__ import annotations

import html
import os
from datetime import date, datetime, timezone

from ..storage.events import is_upcoming
from .lists import venue_name
from ..model import TZ

NAME = "Go Do Smth"
# The site's own, in the order index.html has them.
STYLES = "\n".join(f'<link rel="stylesheet" href="/css/{name}.css">' for name in (
    "base", "header", "list", "details", "dialogs", "venues", "map", "days", "dashboard", "day-cards", "lists"))


def site() -> str:
    """Previews need full addresses, and the API isn't told its own on AWS."""
    return os.environ.get("SITE_URL") or "https://godosmth.com"


def short(text: str, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def page(title: str, about: str, own: str = "", to: str = "", status: int = 200, cache: str = "no-store") -> dict:
    """`own` is this page's address and `to` where it leads: both made here from checked ids, never from anyone's words.
    Without `to` it stays put. Messaging apps don't get the script's redirect, in case one would follow it past the tags."""
    title, about = html.escape(short(title, 200)), html.escape(short(about, 300))
    address = f'<meta property="og:url" content="{html.escape(site() + own)}">\n' if own else ""
    go = f'<script>if (!/bot|facebookexternalhit/i.test(navigator.userAgent)) location.replace("{to}");</script>\n' if to else ""
    body = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{title} · {NAME}</title>
<meta name="description" content="{about}">
<meta property="og:site_name" content="{NAME}">
<meta property="og:type" content="website">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{about}">
<meta property="og:image" content="{html.escape(site())}/icon-180.png">
{address}<meta name="twitter:card" content="summary">
<meta name="twitter:title" content="{title}">
<meta name="twitter:description" content="{about}">
<meta name="twitter:image" content="{html.escape(site())}/icon-180.png">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/icon-180.png">
{go}<script>try {{ if (localStorage.getItem("theme") === "dark") document.documentElement.dataset.theme = "dark"; }} catch {{ /* light */ }}</script>
{STYLES}
</head>
<body>
<main class="preview">
<img src="/icon.svg" width="40" height="40" alt="{NAME}">
<h1>{title}</h1>
<p>{about}</p>
<a class="action primary" href="{to or "/"}">{"Open on " + NAME if to else "See what's on"}</a>
</main>
</body>
</html>
"""
    return {"statusCode": status, "headers": {"Content-Type": "text/html; charset=utf-8", "Cache-Control": cache}, "body": body}


def when(event: dict, now: datetime) -> str:
    """"Fri, Jan 8 at 8:30 PM", with the year if it isn't this one."""
    this_year = now.astimezone(TZ).year

    def day(d: date) -> str:
        return f"{d:%a, %b} {d.day}" + (f", {d.year}" if d.year != this_year else "")
    if event["all_day"]:
        first, last = (date.fromisoformat(str(event.get(k) or event["start"])[:10]) for k in ("start", "end"))
        return day(first) if first == last else f"{day(first)} – {day(last)}"
    start = datetime.fromisoformat(event["start"]).astimezone(TZ)
    return f"{day(start.date())} at {start.hour % 12 or 12}{f':{start:%M}' if start.minute else ''} {start:%p}"


def event_page(event: dict | None, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    if event is None:
        return page("This event isn't here", "It's over, or no longer listed.", status=404, cache="public, max-age=60")
    where = [venue_name(event["venue"]), event.get("neighborhood"), event.get("city")]
    about = " · ".join([when(event, now), ", ".join(w for w in where if w)])
    own, cache = f"/api/public/event/{event['id']}", "public, max-age=60, s-maxage=600"
    if not is_upcoming(event, now):
        today = not event["all_day"] and datetime.fromisoformat(event["start"]).astimezone(TZ).date() == now.astimezone(TZ).date()
        return page(event["title"], f"{'Already started' if today else 'This one has been and gone'}: {about}", own, cache=cache)
    if event.get("status") != "active":
        return page(event["title"], f"No longer listed by the venue: {about}", own, cache=cache)
    return page(event["title"], about, own, f"/#event/{event['id']}", cache=cache)


def list_page(shared: dict | None) -> dict:
    """The same answer for a draft, one taken down, and one that never was. Not kept, so publishing works at once."""
    if shared is None:
        return page("This list isn't here", "It isn't published, or it may have been taken down.", status=404)
    count = len(shared["picks"])
    by = f"{count} pick{'' if count == 1 else 's'}" + (f" by {shared['by']}" if shared["by"] else "")
    about = f"{by}: {shared['intro'] or ', '.join(p['title'] for p in shared['picks'])}"
    return page(shared["title"], about, f"/api/public/list/{shared['id']}", f"/#list/{shared['id']}",
                cache="public, max-age=0, s-maxage=60")


def nothing_here() -> dict:
    return page("This link doesn't work", "Part of it may be missing.", status=404)
