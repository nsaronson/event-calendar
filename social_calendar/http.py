"""Polite fetching: every request here

- names itself (USER_AGENT),
- obeys the site's robots.txt (Google's rules: longest match wins, * and $),
- sends one request at a time per host, MIN_GAP seconds apart (or the
  site's robots.txt Crawl-delay, if it asks for longer),
- backs off on 429/5xx, honoring Retry-After,
- is fetched at most once per run (GETs are cached in memory).
"""
from __future__ import annotations

import gzip
import json
import re
import threading
import time
import urllib.error
import urllib.request
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

USER_AGENT = "Mozilla/5.0 (compatible; social-calendar/1.0; personal event calendar; one request at a time)"
# Some servers hang up on anything starting "Mozilla/5.0 (compatible", but welcome
# a tool that just gives its name. Same tool, same facts, for these hosts only.
PLAIN_AGENT = "social-calendar/1.0 (personal event calendar; one request at a time)"
PLAIN_HOSTS = {"www.somervilletheatre.com", "www.capitoltheatreusa.com", "www.crystalballroomboston.com", "bostix.org"}
ROBOTS_NAME = "social-calendar"
# Used as their docs say, with our own key. SerpApi's robots.txt keeps crawlers
# off this address, which is also where its customers' requests go.
KEYED_APIS = {"https://serpapi.com/search.json"}
RETRY = {429, 500, 502, 503, 504}
MIN_GAP = 0.5  # seconds between requests to one host, unless robots.txt asks for more
MAX_CRAWL_DELAY = 20  # Somerville's library asks for 20
MAX_WAIT = 60  # longest Retry-After we'll sit through

_lock = threading.Lock()
_host_locks: dict[str, threading.Lock] = {}
_last_hit: dict[str, float] = {}
_robots: dict[str, list[tuple[bool, str]] | None] = {}
_delay: dict[str, float] = {}  # host -> Crawl-delay from robots.txt
_cache: dict[str, str] = {}


class Disallowed(Exception):
    """robots.txt asks tools like us not to read this address."""


def reset() -> None:
    """Forget cached pages and robots rules (start of each run, and tests)."""
    with _lock:
        _robots.clear()
        _delay.clear()
        _cache.clear()
        _last_hit.clear()


# ------------------------------------------------------------------ robots

def crawl_delay(text: str, agent: str = ROBOTS_NAME) -> float:
    """Crawl-delay for our agent (or *), in seconds; 0 when not given."""
    delays, agents, reading_agents = {}, [], False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        field, value = (part.strip() for part in line.split(":", 1))
        field = field.lower()
        if field == "user-agent":
            agents = agents if reading_agents else []
            agents.append(value.lower())
            reading_agents = True
            continue
        reading_agents = False
        if field == "crawl-delay":
            try:
                for a in agents:
                    delays[a] = float(value)
            except ValueError:
                pass
    mine = [v for a, v in delays.items() if a != "*" and a in agent.lower()]
    return min(MAX_CRAWL_DELAY, mine[0] if mine else delays.get("*", 0.0))


def parse_robots(text: str, agent: str = ROBOTS_NAME) -> list[tuple[bool, str]] | None:
    """The (allow, path pattern) rules for our agent, or for * when not named."""
    groups: list[tuple[list[str], list[tuple[bool, str]]]] = []
    agents: list[str] = []
    rules: list[tuple[bool, str]] = []
    reading_agents = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        field, value = (part.strip() for part in line.split(":", 1))
        field = field.lower()
        if field == "user-agent":
            if not reading_agents:
                agents, rules = [], []
                groups.append((agents, rules))
            agents.append(value.lower())
            reading_agents = True
        elif field in ("allow", "disallow"):
            reading_agents = False
            if groups and value:
                rules.append((field == "allow", value))
            # "Disallow:" with nothing after it allows everything: no rule.
        else:
            reading_agents = False
    mine = [r for a, r in groups if any(x != "*" and x in agent.lower() for x in a)]
    if mine:
        return [rule for r in mine for rule in r]
    star = [r for a, r in groups if "*" in a]
    return [rule for r in star for rule in r] if star else None


def _pattern(path: str) -> re.Pattern:
    anchored = path.endswith("$")
    body = re.escape(path.rstrip("$")).replace(r"\*", ".*")
    return re.compile(body + ("$" if anchored else ""))


def path_allowed(rules: list[tuple[bool, str]] | None, path: str) -> bool:
    if not rules:
        return True
    best_len, allowed = -1, True
    for allow, pattern in rules:
        if _pattern(pattern).match(path):
            length = len(pattern)
            if length > best_len or (length == best_len and allow):
                best_len, allowed = length, allow
    return allowed


def robots_rules(url: str):
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    with _lock:
        if origin in _robots:
            return _robots[origin]
    try:
        text = _get(origin + "/robots.txt", {}, attempts=2)
        rules = parse_robots(text)
        with _lock:
            _delay[parts.netloc] = crawl_delay(text)
    except urllib.error.HTTPError as error:
        # None published (4xx) means no limits. A server error means "try later";
        # we treat it as no limits too, like the big search engines do.
        rules = None if error.code != 401 and error.code != 403 else [(False, "/")]
    except (urllib.error.URLError, TimeoutError):
        rules = None
    with _lock:
        _robots[origin] = rules
    return rules


def allowed(url: str) -> bool:
    if url.split("?")[0] in KEYED_APIS:
        return True
    parts = urlsplit(url)
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return path_allowed(robots_rules(url), path)


# ------------------------------------------------------------------ fetching

def _wait_turn(host: str) -> threading.Lock:
    with _lock:
        lock = _host_locks.setdefault(host, threading.Lock())
    return lock


def _retry_after(error: urllib.error.HTTPError, attempt: int) -> float:
    value = error.headers.get("Retry-After") if error.headers else None
    if value:
        try:
            return min(MAX_WAIT, max(0.0, float(value)))
        except ValueError:
            try:
                return min(MAX_WAIT, max(0.0, parsedate_to_datetime(value).timestamp() - time.time()))
            except (TypeError, ValueError):
                pass
    return 2.0**attempt


def _get(url: str, headers: dict, *, method="GET", data=None, attempts=4) -> str:
    host = urlsplit(url).netloc
    agent = PLAIN_AGENT if host in PLAIN_HOSTS else USER_AGENT
    request = urllib.request.Request(
        url, data=data, method=method, headers={"User-Agent": agent, "Accept-Encoding": "gzip", **headers}
    )
    for attempt in range(attempts):
        with _wait_turn(host):  # one request at a time per host, spaced out
            wait = max(MIN_GAP, _delay.get(host, 0.0))
            gap = wait - (time.monotonic() - _last_hit.get(host, -wait))
            if gap > 0:
                time.sleep(gap)
            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    body = response.read()
                    if response.headers.get("Content-Encoding", "").lower() == "gzip" or body[:2] == b"\x1f\x8b":
                        body = gzip.decompress(body)  # some servers compress even when not asked
                    return body.decode("utf-8", "replace")
            except urllib.error.HTTPError as error:
                if error.code not in RETRY or attempt == attempts - 1:
                    raise
                pause = _retry_after(error, attempt)
            except (urllib.error.URLError, TimeoutError):
                if attempt == attempts - 1:
                    raise
                pause = 2.0**attempt
            finally:
                _last_hit[host] = time.monotonic()
        time.sleep(pause)
    raise AssertionError("unreachable")


def fetch(url: str, *, method="GET", data: bytes | None = None, headers=None, attempts=4) -> str:
    """Fetch a URL politely (see the top of this file). Raises Disallowed when
    robots.txt says no, HTTPError for other failures."""
    if not allowed(url):
        raise Disallowed(f"robots.txt disallows {url}")
    cacheable = method == "GET" and data is None
    key = f"{url}\n{json.dumps(headers or {}, sort_keys=True)}"
    if cacheable and key in _cache:
        return _cache[key]
    text = _get(url, headers or {}, method=method, data=data, attempts=attempts)
    if cacheable:
        with _lock:
            _cache[key] = text
    return text


def fetch_json(url: str, **kwargs):
    return json.loads(fetch(url, **kwargs))
