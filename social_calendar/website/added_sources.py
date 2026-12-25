"""Sources and reminders added from the website.

Kept in the flags table under a shared "_site" user, so they need no new
storage. Only these kinds of source can be added this way, because they need
no site-specific code:

- jsonld              any page with schema.org Event data
- squarespace_events  a Squarespace events page
- tribe               a WordPress site using The Events Calendar
- ical                a calendar feed (.ics), linked from the page or pasted
- weekly              something on the same night every week

Weekly events, whether added here or typed into config.toml, can be edited on
the website. An edit is stored as "edit:<source>" and replaces those details
from then on, so later changes to them in config.toml need the edit reset.

Anything else is saved as a reminder to add by hand later.

A check reads only a few pages, one at a time, within Visit's time limit.
Every address, including ones found on a page or reached by a redirect, must
be a public website and allowed by that site's robots.txt.
"""
from __future__ import annotations

import html
import ipaddress
import json
import re
import secrets
import socket
import time
import urllib.error
import urllib.request

from datetime import date, datetime, timedelta, timezone
from http.client import HTTPException
from urllib.parse import urlencode, urljoin, urlparse, urlsplit

from . import posts
from ..collecting.fetching import MIN_GAP, USER_AGENT, crawl_delay, parse_robots, path_allowed
from ..sources.calendar_feed import is_calendar, parse_ical, places, read_components
from ..model import TZ
from ..sources.helpers import WEEKDAYS, Window, clean
from ..sources.formats import parse_jsonld, parse_squarespace

SITE = "_site"  # the shared "user" these are stored under
KINDS = ("jsonld", "squarespace_events", "tribe", "ical", "weekly")
TRIBE_PAGE = 20  # events per request; some sites time out on more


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


class Blocked(Exception):
    """robots.txt asks tools like us not to read this address."""


class OutOfTime(Exception):
    """The check has used up its time or its number of pages."""


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    max_redirections = 4

    def __init__(self, follow):
        self.follow = follow

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        req.timeout = self.follow(newurl)  # raises if we shouldn't go there
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def safe_fetch(url: str, limit: int = 3_000_000, deadline: float | None = None, may_read=None) -> tuple[str, str]:
    """Fetch a public page once, quickly. Returns (final address, text).
    `deadline` is a time.monotonic() value; `may_read(url)` is asked before
    following a redirect and raises if it's not allowed."""
    deadline = deadline or time.monotonic() + 12

    def seconds_left() -> float:
        left = deadline - time.monotonic()
        if left <= 0.2:
            raise OutOfTime("that site is too slow to check")
        return min(8, left)

    def follow(target: str) -> float:
        check_address(target)
        if may_read:
            may_read(target)
        return seconds_left()

    check_address(url)
    opener = urllib.request.build_opener(_CheckedRedirects(follow))
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with opener.open(request, timeout=seconds_left()) as response:
        body = b""
        while len(body) < limit:
            seconds_left()  # a page that trickles in can't outlast the deadline
            part = response.read1(min(65536, limit - len(body)))
            if not part:
                break
            body += part
        return response.geturl(), body.decode("utf-8", "replace")


class Visit:
    """One check's worth of reading: a time limit, a page limit, pauses
    between pages on the same site, and robots.txt for every address."""

    def __init__(self, seconds: float = 14, pages: int = 8):
        self.deadline, self.pages = time.monotonic() + seconds, pages
        self.robots: dict[str, tuple] = {}
        self.last: dict[str, float] = {}

    def rules(self, url: str) -> tuple:
        """(robots rules, crawl delay) for a site, read once."""
        origin = "{0.scheme}://{0.netloc}".format(urlsplit(url))
        if origin not in self.robots:
            try:
                _, text = safe_fetch(origin + "/robots.txt", limit=500_000, deadline=self.deadline)
                self.robots[origin] = parse_robots(text), crawl_delay(text)
            except urllib.error.HTTPError as error:  # none published: allowed
                fine = error.code >= 500 or error.code in (404, 410)
                self.robots[origin] = None if fine else [(False, "/")], 0.0
            except (OSError, HTTPException):
                self.robots[origin] = None, 0.0
        return self.robots[origin]

    def may_read(self, url: str) -> None:
        parts = urlsplit(url)
        if not path_allowed(self.rules(url)[0], (parts.path or "/") + (f"?{parts.query}" if parts.query else "")):
            raise Blocked(url)

    def get(self, url: str) -> tuple[str, str]:
        if self.pages <= 0:
            raise OutOfTime("too many pages")
        self.pages -= 1
        self.may_read(url)  # safe_fetch checks the address itself, each time
        host = urlsplit(url).netloc
        if host in self.last:
            wait = self.last[host] + max(MIN_GAP, self.rules(url)[1]) - time.monotonic()
            if time.monotonic() + wait > self.deadline - 1:
                raise OutOfTime("that site asks for long pauses between pages")
            time.sleep(max(0, wait))
        try:
            return safe_fetch(url, deadline=self.deadline, may_read=self.may_read)
        finally:
            self.last[host] = time.monotonic()


# ------------------------------------------------------------------- checks

def page_name(page: str) -> str:
    for pattern in (r'<meta property="og:site_name" content="([^"]+)"', r"<title>(.*?)</title>"):
        found = re.search(pattern, page, re.S | re.I)
        if found:
            return re.split(r"\s+[|–—-]\s+", clean(found.group(1)))[0][:80]
    return ""


FAILURES = (Blocked, OutOfTime, Unsafe, OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError)
WIDGETS = {  # calendars that load from a service we can't read (Google's robots.txt rules its feeds out)
    r"google\.com/calendar/(?:[\w/]+/)?embed": "an embedded Google Calendar",
    r"elfsight": "an Elfsight widget",
    r"eventscalendar\.co\b|inffuse": "an Events Calendar (eventscalendar.co) widget",
    r"tockify\.com": "a Tockify widget",
    r"widget(?:v3)?\.bandsintown\.com|bit-widget": "a Bandsintown widget",
    r"widget(?:-app)?\.songkick\.com": "a Songkick widget",
    r"widgets?\.dice\.fm": "a DICE widget",
    r"eventbrite\.com/static/widgets": "an Eventbrite widget",
    r"sociablekit\.com": "a SociableKIT widget",
    r"widgets?\.seetickets|seetickets-": "a See Tickets widget",
    r"tixr\.com/(?:widget|embed)": "a Tixr widget",
}
EVENTS_PATH = re.compile(
    r"(?:upcoming-?)?(?:events?|shows?|concerts?)(?:-calendar|-list|-?schedule)?|(?:events?-)?calendar|schedule|"
    r"whats-?on|live-?music|performances|upcoming|music", re.I)
EVENTS_TEXT = re.compile(
    r"(?:our |all |see |view |full |upcoming |live )*(?:events?|shows|concerts|calendar|schedule|music|performances|what.?s on)"
    r"(?: (?:&|and) (?:events|shows|tickets|calendar))?(?: calendar| schedule)?", re.I)


def same_site(a: str, b: str) -> bool:
    def host(u):
        return (urlsplit(u).hostname or "").removeprefix("www.")
    return host(a) == host(b)


def attributes(tag: str) -> dict[str, str]:
    return {k.lower(): html.unescape(a or b) for k, a, b in re.findall(r"""([\w:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""", tag)}


def links(page: str, base: str) -> list[tuple[str, str]]:
    found = []
    for tag, text in re.findall(r"<a\b([^>]*)>(.*?)</a>", page, re.S | re.I):
        href = attributes(tag).get("href", "").strip()
        if href:
            try:
                found.append((urljoin(base, href).split("#")[0], clean(text)))
            except ValueError:
                continue
    return found


def event_links(page: str, base: str) -> list[str]:
    """Up to two links on a home page that look like the events page."""
    scores: dict[str, int] = {}
    for url, text in links(page, base):
        if not url.startswith("http") or not same_site(url, base) or url.rstrip("/") == base.rstrip("/"):
            continue
        path = urlsplit(url).path.strip("/")
        score = (2 if EVENTS_PATH.fullmatch(path) else 0) + (1 if EVENTS_TEXT.fullmatch(text) else 0)
        if score:
            scores[url] = max(score, scores.get(url, 0))
    return sorted(scores, key=scores.get, reverse=True)[:2]


def tribe_site(page: str, base: str) -> str | None:
    """The WordPress address, if the page uses The Events Calendar."""
    if not re.search(r"/plugins/the-events-calendar/|tribe-events|tribe/events/v1", page):
        return None
    for tag in re.findall(r"<link\b[^>]*>", page, re.I):
        found = attributes(tag)
        if found.get("rel") == "https://api.w.org/":
            root = urljoin(base, found.get("href", ""))
            if same_site(root, base) and root.rstrip("/").endswith("/wp-json"):
                return root.rstrip("/").removesuffix("/wp-json")
    return "{0.scheme}://{0.netloc}".format(urlsplit(base))


def feed_links(page: str, base: str) -> list[str]:
    """Calendar feeds the page offers, likeliest first. A page with a feed
    link on every event has no feed of its own, so those are left out."""
    sure, maybe = [], []
    for tag in re.findall(r"<link\b[^>]*>", page, re.I):
        found = attributes(tag)
        if found.get("type", "").lower() == "text/calendar" and found.get("href"):
            sure.append(urljoin(base, found["href"]))
    for url, _ in links(page, base):
        if url.startswith("webcal://"):
            sure.append("https://" + url.removeprefix("webcal://"))
        elif url.startswith("http") and (urlsplit(url).path.lower().endswith(".ics") or "ical=1" in urlsplit(url).query):
            maybe.append(url)
    maybe = list(dict.fromkeys(maybe))
    return list(dict.fromkeys(sure + (maybe if len(maybe) <= 3 else [])))[:2]


def runs_own_code(page: str) -> bool:
    """Little or no text until the page's scripts have run."""
    shell = re.search(r"""<(?:div|main)\b[^>]*\bid=["']?(?:root|app|__next|__nuxt|___gatsby)\b""", page, re.I)
    if not shell and len(re.findall(r"<script\b[^>]*\ssrc=", page, re.I)) < 3:
        return False
    body = re.sub(r"<(script|style|noscript|template|svg|head)\b.*?</\1>", " ", page, flags=re.S | re.I)
    return len(clean(body)) < 300


def why(error: Exception, what: str) -> str:
    """A reason a page or feed couldn't be used, in plain words."""
    if isinstance(error, Blocked):
        return f"the site's robots.txt asks automated tools not to read {what}"
    if isinstance(error, urllib.error.HTTPError):
        if error.code in (401, 403):
            return f"the site refuses automated requests for {what} (error {error.code})"
        if error.code in (404, 410):
            return f"{what} wasn't found (error {error.code})"
        return f"{what} answered with an error ({error.code}), so it may be worth trying again later"
    if isinstance(error, (OutOfTime, TimeoutError)) or "timed out" in str(error):
        return f"{what} took too long to load, so it may be worth trying again later"
    if isinstance(error, (OSError, HTTPException)):
        return f"{what} didn't load"
    return f"{what} couldn't be read"


class Finder:
    """Looks for events on one page in each format we can read, and notes
    why each one it recognized didn't work out."""

    def __init__(self, visit: Visit, now: datetime):
        self.visit, self.now, self.window = visit, now, Window(now, 120)
        self.empty = self.untimed = False
        self.problems: list[str] = []
        self.widgets: list[str] = []
        self.scripted = False

    def usable(self, events) -> list:
        """The ones that would show up on the site."""
        upcoming = [e for e in events if e.upcoming(self.now)]
        shown = [e for e in upcoming if e.timed or e.end is not None]
        if not upcoming:
            self.empty = True
        elif not shown:
            self.untimed = True
        return sorted(shown, key=lambda e: e.start.isoformat())

    def result(self, kind: str, url: str, events: list, count: int = 0, where=(), **settings) -> dict:
        found = {"ok": True, "url": url, "type": kind, "count": count or len(events), **settings,
                 "sample": [{"title": e.title, "start": e.start.isoformat()} for e in events[:5]]}
        if len(where) > 1:
            found["warning"] = (f"These events are at {len(where)} or more different places, "
                                "but all of them will be listed at the one venue you enter.")
        return found

    def look(self, url: str, page: str) -> dict | None:
        settings = {"url": url, "venue": ""}
        if is_calendar(page):
            return self.calendar(url, url, page)
        if "eventlist-event" in page:
            if events := self.usable(parse_squarespace("check", settings, page, self.window)):
                return self.result("squarespace_events", url, events)
        # Asked before schema.org data, which often covers only part of the calendar.
        site = tribe_site(page, url)
        if site and (found := self.tribe(site, url)):
            return found
        try:
            events = parse_jsonld("check", settings, page)
        except (KeyError, TypeError, ValueError, AttributeError):
            events = []
        if events and (events := self.usable(events)):
            return self.result("jsonld", url, events)
        for feed in feed_links(page, url):
            try:
                final, text = self.visit.get(feed)
                # One lone event is an "add to my calendar" link, not a feed.
                items = read_components(text)[1] if is_calendar(text) else []
                if len(items) == 1 and "RRULE" not in items[0]:
                    continue
                if found := self.calendar(url, feed, text):
                    return found
            except FAILURES as error:
                self.problems.append(why(error, "its calendar feed"))
        self.widgets += [name for pattern, name in WIDGETS.items() if re.search(pattern, page, re.I)]
        self.scripted = self.scripted or runs_own_code(page)
        return None

    def calendar(self, url: str, feed: str, text: str) -> dict | None:
        if not is_calendar(text):
            self.problems.append("its calendar feed didn't return a calendar")
            return None
        events = self.usable(parse_ical("check", {"url": url, "venue": ""}, text, self.window))
        return self.result("ical", url, events, where=places(text), feed=feed) if events else None

    def tribe(self, site: str, url: str) -> dict | None:
        first = self.window.first
        query = urlencode({"per_page": TRIBE_PAGE, "page": 1, "start_date": f"{first} 00:00:00",
                           "end_date": f"{first + timedelta(days=120)} 23:59:59"})
        try:
            _, text = self.visit.get(f"{site}/wp-json/tribe/events/v1/events?{query}")
            data = json.loads(text)
            items = [i for i in data["events"] if not i.get("all_day")
                     and datetime.fromisoformat(i["start_date"]).replace(tzinfo=TZ) > self.now]
            if not items:
                self.empty, self.untimed = self.empty or not data["events"], self.untimed or bool(data["events"])
                return None
            halls = {str((i.get("venue") or {}).get("venue")) for i in items if isinstance(i.get("venue"), dict)}
            found = self.result("tribe", url, [], count=max(len(items), int(data.get("total") or 0)), where=halls, site=site)
            found["sample"] = [{"title": clean(i["title"]), "start": datetime.fromisoformat(i["start_date"]).replace(tzinfo=TZ).isoformat()}
                               for i in items[:5]]
            return found
        except FAILURES as error:
            self.problems.append(why(error, "its event list (The Events Calendar for WordPress)"))
            return None

    def reason(self, followed: bool) -> str:
        if self.empty:
            return "this app can read its calendar, but nothing upcoming is listed right now"
        if self.untimed:
            return "this app can read its events, but they don't say what time they start, so they wouldn't be shown"
        if self.problems:
            return self.problems[0]
        if self.widgets:
            return f"its calendar looks like {self.widgets[0]}, which this app can't read on its own"
        if self.scripted:
            return "the events seem to appear only after the page runs its own code, which this check doesn't do"
        return ("no event listings in a format this app reads on its own"
                + (", here or on the events page it links to" if followed else "")
                + "; save it as a reminder and it can be added by hand")


def check(url: str, now: datetime | None = None, seconds: float = 14) -> dict:
    """What, if anything, we could collect from this page."""
    now = now or datetime.now(timezone.utc)
    url = re.sub(r"^webcal://", "https://", url.strip())
    visit = Visit(seconds)
    try:
        final, page = visit.get(url)
    except (Blocked, OutOfTime, OSError, HTTPException) as error:
        return {"ok": False, "url": url, "reason": why(error, "this page")}
    name = read_components(page)[0][:80] if is_calendar(page) else page_name(page)
    finder, followed = Finder(visit, now), False
    found = finder.look(final, page)
    if not found and urlsplit(final).path.strip("/").lower() in ("", "home", "index.html", "index.php"):
        for link in event_links(page, final):
            try:
                there, text = visit.get(link)
            except FAILURES as error:
                finder.problems.append(why(error, "its events page"))
                continue
            if not same_site(there, final):
                continue
            followed = True
            if found := finder.look(there, text):
                found["via"] = "on its events page"
                break
    if found:
        return {**found, "name": name}
    reason = finder.reason(followed)
    if not same_site(url, final):
        reason = f"that address leads to {urlsplit(final).hostname}, and {reason}"
    return {"ok": False, "url": final, "name": name, "reason": reason}


# ------------------------------------------------------------------ storage

def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "source"


def listing(flags) -> dict:
    items = flags.for_user(SITE)
    sources = [{"id": k, **v} for k, v in items.items() if k.startswith("source:") and v.get("type") != "weekly"]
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
        item.update(weekly_details(data, config))
    else:
        item["classify"] = bool(data.get("classify", True))
        if needs := {"tribe": "site", "ical": "feed"}.get(kind):  # from our own check, never the browser
            item[needs] = str(data.get(needs) or "")[:1000]
            check_address(item[needs])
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
    settings = {k: item[k] for k in ("type", "url", "site", "feed", "venue", "category") if item.get(k)}
    if item["type"] == "weekly":
        settings.update({k: item[k] for k in WEEKLY_DETAILS if k in item}, horizon_days=28)
        if not item.get("days"):  # added before a weekly event could have several days
            settings["days"] = {item["weekday"]: item.get("time") or ""}
        if item.get("week_of_month"):
            settings.update(horizon_days=MONTHLY_DAYS, allow_empty=True)
    else:
        settings["classify"] = bool(item.get("classify", True))
    if item["type"] == "tribe":
        settings["per_page"] = TRIBE_PAGE
    return settings


# ------------------------------------------------------- events typed by hand

WEEKLY_DETAILS = ("title", "days", "week_of_month", "venue", "url", "category", "details", "price",
                  "from", "until", "skip_dates")
MONTHLY_DAYS = 45  # far enough ahead to always include the next one


def weekly_details(data: dict, config: dict, known_url: str = "") -> dict:
    """A weekly event's details from the website's form, checked."""
    def text(key, limit):
        return clean(str(data.get(key) or ""))[:limit]

    def day(value, what):
        try:
            return date.fromisoformat(str(value)).isoformat()
        except ValueError:
            raise ValueError(f"{what} isn't a date") from None

    title, venue = text("name", 80), text("venue", 200)
    if not (title and venue):
        raise ValueError("a name and a venue (with its address) are needed")
    if data.get("category") not in config["categories"]:
        raise ValueError("pick a category")
    days = data.get("days") or {data.get("weekday"): data.get("time")}
    if not isinstance(days, dict):
        raise ValueError("pick a day of the week")
    days = {str(d).lower(): str(clock or "") for d, clock in days.items()}
    if not set(days) <= set(WEEKDAYS):
        raise ValueError("pick a day of the week")
    if not all(c == "" or re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", c) for c in days.values()):
        raise ValueError("time should look like 19:30")
    url = str(data.get("url") or "").strip()[:500]
    if url != known_url:
        check_address(url)
    found = {"title": title, "venue": venue, "url": url, "category": data["category"],
             "days": {d: days[d] for d in WEEKDAYS if d in days}}
    if details := text("details", 500):
        found["details"] = details
    if data.get("week_of_month"):
        if str(data["week_of_month"]) not in "1234" or len(str(data["week_of_month"])) != 1:
            raise ValueError("pick which week of the month")
        found["week_of_month"] = int(data["week_of_month"])
    if (price := str(data.get("price") if data.get("price") is not None else "").strip()):
        if not re.fullmatch(r"\d{1,4}(\.\d{1,2})?", price):
            raise ValueError("price should be a number, or 0 for free")
        found["price"] = price  # text: DynamoDB doesn't take floats
    for key, what in (("from", "the first date"), ("until", "the last date")):
        if data.get(key):
            found[key] = day(data[key], what)
    if found.get("from", "") > found.get("until", "9999"):
        raise ValueError("the last date is before the first")
    skipped = data.get("skip_dates") or []
    if not isinstance(skipped, list) or len(skipped) > 100:
        raise ValueError("too many skipped dates")
    if skipped:
        found["skip_dates"] = sorted({day(d, "a skipped date") for d in skipped})
    return found


def edited(settings: dict, change: dict, config: dict) -> dict:
    """A weekly source's settings with the website's edit in place of its details."""
    kept = {k: v for k, v in settings.items() if k not in (*WEEKLY_DETAILS, "weekday", "time")}
    new = {k: v for k, v in change.items() if k in WEEKLY_DETAILS}
    if new.get("category") not in config["categories"]:
        new["category"] = settings["category"]  # its category was removed from config.toml
    if new.get("week_of_month"):
        kept["horizon_days"] = max(MONTHLY_DAYS, kept.get("horizon_days", 0))
    # allow_empty: fewer dates than before is what was asked for, not a fault.
    return {**kept, **new, "allow_empty": True}


def all_sources(flags, config: dict) -> dict:
    """config.toml's sources and the website's, with weekly events as edited
    there and the ones removed there left out."""
    items = flags.for_user(SITE)
    found = {**web_sources(flags, config), **config["sources"]}
    if one_time := posts.source(flags):
        found[posts.SOURCE] = one_time
    for name, settings in list(found.items()):
        change = items.get(f"edit:{name}")
        if not change or settings.get("type") != "weekly":
            continue
        if change.get("off"):
            del found[name]
        elif change.get("title"):
            found[name] = edited(settings, change, config)
    return found


CHECK_DAYS = 60  # weekly events never update themselves, so ask this often whether they're still on


def hand_events(flags, config: dict, today: date | None = None) -> list[dict]:
    """Every weekly event, for the website's list and its form. `ask`: it's
    been a while since anyone said it's still happening."""
    items, rows = flags.for_user(SITE), []
    today = today or datetime.now(TZ).date()
    for name, original in {**web_sources(flags, config), **config["sources"]}.items():
        if original.get("type") != "weekly":
            continue
        change = items.get(f"edit:{name}") or {}
        now = edited(original, change, config) if change.get("title") else original
        row = {k: now[k] for k in WEEKLY_DETAILS if k in now}
        row["days"] = {d: c or "" for d, c in (now.get("days") or {now["weekday"]: now.get("time")}).items()}
        if row.get("price") is not None:
            row["price"] = f"{float(row['price']):g}"
        if row.get("week_of_month"):
            row["week_of_month"] = int(row["week_of_month"])
        rows.append({"key": name, **row, "off": bool(change.get("off")), "edited": bool(change.get("title")),
                     "built_in": name in config["sources"]})
        said = [items.get(f"source:{name}", {}).get("added_at"), change.get("edited_at"), items.get(f"checked:{name}", {}).get("at")]
        if name in config["sources"]:
            said.append(str(config.get("weekly_checked", "")))
        checked = max((s[:10] for s in said if s), default="")
        over = now.get("until") and str(now["until"]) < today.isoformat()
        rows[-1].update(checked=checked, ask=bool(checked) and not change.get("off") and not over
                        and checked <= (today - timedelta(days=CHECK_DAYS)).isoformat())
    return sorted(rows, key=lambda r: r["title"].lower())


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
