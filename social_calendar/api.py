"""The website's API, run as a Lambda behind a function URL (and locally by scripts/serve.py).

GET  /api/config          sign-in settings (no sign-in needed)
POST /api/session         swap a Google sign-in (1 hour) for our own 30-day login
GET  /api/feed/<t>.ics    my starred and going events as a calendar feed (the link is the key)
GET  /api/public/events   upcoming events, for anyone (no sign-in needed); some may have
                          ended since the list was made. /api/public/events/<version>
                          is the same list, for a page that knows which one it needs
GET  /api/public/lists/<id>  a published list of picks, for anyone with its link
GET  /api/public/event/<id>, /api/public/list/<id>  small web pages: what a texted link
                          previews as, which send people on to the site (previews.py)
POST /api/suggest         leave a suggestion or a note (no sign-in needed); the owner
                          reads them in GET /api/sources, and DELETE /api/suggest/<id>
GET  /api/mine            what's added to that list when I'm signed in: my flags and settings,
                          delisted events I marked, and the version of the list to use
GET  /api/events          both in one, made from scratch: for pages opened before
                          /api/mine, and if the other two fail
GET  /api/admin           the last sync's summary, and how each source did (owner only,
                          like everything under /api/sources and /api/reminders)
PUT  /api/admin/lists/<id>  {"blocked": true} takes down anyone's list; false lets them publish it again
POST /api/admin/clear-new  {"at": ...}: empty that update's list of new shows
PUT  /api/flags/<id>      change my flags on one event: {"star": true} etc.;
                          star is Saved, and like and dislike are the thumbs
GET  /api/lists           my lists of picks; POST {"title", "add": <event id>} makes one
PUT  /api/lists/<id>      change one of mine; send only what changes: "title", "by",
                          "intro", "public", {"add": <event id>}, {"remove": <show>},
                          {"own": {"title", "venue", "date", "time", "url"}} (an event not on the site),
                          {"pick": {"key", "note", "only"}}, {"order": [<show>...]};
                          DELETE removes it
GET  /api/history         events I marked "going", including past ones
PUT  /api/profile         change my settings; send only what changes:
                          {"address": "..."} home address ("" removes it),
                          {"add": {"fav_venues": "The Club"}}, or "remove"; also
                          fav_series, hidden_venues, hidden_series, hidden_films,
                          fav_only, more_of, less_of (categories; adding one to
                          more_of takes it out of less_of, and the other way round),
                          {"emails": bool}, {"new_feed_link": true}
GET  /api/sources         sources and reminders added on the website, and the categories
POST /api/sources/check   {"url": ...}: can this page be collected? with a preview
POST /api/sources         add one ({"url": ...} for a page, or {"type": "weekly", ...});
                          its events are collected straight away
POST /api/posts           {"text": ...}: draft events read from a pasted post; saves nothing
POST /api/once            add a one-time event; PUT or DELETE /api/once/<id> to change it
POST /api/tag             {"id", "category"}: correct a show's category on every date; "" = automatic
POST /api/reminders       {"name", "url", "note"}: a source to add by hand later
DELETE /api/sources/<id>  remove a source (its events go) or a reminder
PUT  /api/hand/<name>     edit a weekly event, wherever it was added
DELETE /api/hand/<name>   take a weekly event off the site
POST /api/hand/<name>/reset  put one from config.toml back as it was there
"""
from __future__ import annotations

import base64
import copy
import json
import os
import queue
import re
import threading
import time
from datetime import datetime, timedelta, timezone

from .collecting import fetching, health
from .collecting.collect import categorise, category_list, load_config as read_config, run_source
from .model import TZ, Event, SourceResult
from .sources.helpers import Window
from .storage import public_events as stored_events
from .storage.events import get_store, is_upcoming, save
from .storage.flags import get_flags, name_key, updated
from .storage.places import census_match, get_places, locate
from .website import added_sources, auth, category_fixes, inbox, lists, personal_feed, posts, previews
from .website.auth import AuthError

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
STALE_SECONDS = 3000  # then an older copy is shown while a new one is fetched, up to an hour (MaxTTL in template.yaml)
NAME_LISTS = ("fav_venues", "fav_series", "hidden_venues", "hidden_series", "hidden_films", "fav_only", "more_of", "less_of")
OPPOSITE = {"more_of": "less_of", "less_of": "more_of"}  # a name is in one or neither
PROFILE = "profile"  # stored alongside flags, under this id instead of an event id


def settings(profile: dict, user: str) -> dict:
    return {
        "home": profile.get("home"),
        "hidden_venues": profile.get("hidden_venues", []),
        "hidden_series": profile.get("hidden_series", []),
        "hidden_films": profile.get("hidden_films", []),  # at every theater
        "fav_venues": profile.get("fav_venues", []),
        "fav_series": profile.get("fav_series", []),
        "fav_only": profile.get("fav_only", []),  # categories shown only from favorites
        "more_of": profile.get("more_of", []),  # categories each day opens with more of, or less
        "less_of": profile.get("less_of", []),
        "emails": can_email(user) and profile.get("emails", True),
        "can_email": can_email(user),
        "feed": f"/api/feed/{auth.feed_token(user, int(profile.get('feed_version', 0)), auth.secret())}.ics",
    }


def allowed_emails() -> set[str]:
    """Anyone with a Google account can sign in. These accounts, whose addresses
    Amazon SES has verified, can also get change emails."""
    return {e.strip().lower() for e in os.environ.get("ALLOWED_EMAILS", "").split(",") if e.strip()}


def is_admin(user: str) -> bool:
    """Sources, reminders and the update summary are the owner's alone. On
    AWS that's whoever gets the alert emails; on this computer, its user."""
    admins = {e.strip().lower() for e in os.environ.get("ADMIN_EMAILS", "").split(",") if e.strip()}
    return user.lower() in admins if on_aws() or admins else True


def on_aws() -> bool:
    return bool(os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))


def can_email(user: str) -> bool:
    return user in allowed_emails() or (os.environ.get("DEV_USER") == user and not on_aws())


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
        return auth.read_session(token, auth.secret(), None)
    return auth.verify(token, os.environ["GOOGLE_CLIENT_ID"], None)


def listing(events, mine: dict) -> dict:
    """Upcoming events and what's needed to show them; `mine` adds delisted ones I marked."""
    return stored_events.listing(events.load().values(), category_list(load_config()), lambda e: stored_events.is_active(e) or e["id"] in mine)


def public_events(events, shelf, headers: dict, asked: str = "") -> dict:
    """What anyone can see, as public_events.py made it: nothing about any person is in it.
    CloudFront keeps a copy for PUBLIC_SECONDS, and for STALE_SECONDS more it answers
    from that copy while it fetches a new one. An address with a version (`asked`)
    never means a different list, so it's kept for as long as CloudFront and browsers like."""
    categories = category_list(load_config())
    try:
        version, text = stored_events.ready(events, shelf, categories, asked=asked)
    except Exception as error:  # the list is a shortcut; without it, make one as ever
        print(f"warning: couldn't use the stored list: {type(error).__name__}: {error}")
        version, text = "", stored_events.pack(stored_events.public_listing(events.load().values(), categories))
    kept = f"public, max-age=60, s-maxage={PUBLIC_SECONDS}, stale-while-revalidate={STALE_SECONDS}"
    if asked:
        kept = "public, max-age=86400, immutable" if version == asked else "no-store"
    response = {"statusCode": 200, "headers": {"Content-Type": "application/json", "Cache-Control": kept, "Vary": "Accept-Encoding"}}
    if "gzip" in headers.get("accept-encoding", ""):
        response["headers"]["Content-Encoding"] = "gzip"
        return {**response, "body": text, "isBase64Encoded": True}
    return {**response, "body": stored_events.unpack(text)}


def personal(user: str, events, flags) -> dict:
    """Everything in /api/events that isn't the same for everyone."""
    profile, mine = split_profile(flags.for_user(user))
    hand = added_sources.hand_events(flags, load_config()) if is_admin(user) else []
    return {"user": user, "admin": is_admin(user), "flags": mine, "lists": lists.mine(flags, user), **settings(profile, user),
            **({"hand": [h["key"] for h in hand], "ask": sum(h["ask"] for h in hand) + len(inbox.listing(flags)),
                "once": [o["event"] for o in posts.listing(flags)]} if is_admin(user) else {})}


def route(method: str, path: str, headers: dict, body: str, events=None, flags=None) -> dict:
    if method == "GET" and path == "/api/config":
        return reply(200, {
            "client_id": os.environ.get("GOOGLE_CLIENT_ID", ""),
            "dev": bool(os.environ.get("DEV_USER")) and not os.environ.get("AWS_LAMBDA_FUNCTION_NAME"),
        })
    flags = flags or get_flags()
    shelf = flags.shelf()
    events = stored_events.Marked(events or get_store(), shelf)  # whatever changes events makes the stored list out of date
    lower = {k.lower(): v for k, v in headers.items()}
    found = re.fullmatch(r"/api/public/events(?:/([0-9a-f]{16}))?", path)
    if method == "GET" and found:
        return public_events(events, shelf, lower, found.group(1) or "")
    one_event = lambda event_id: stored_events.event(events, shelf, category_list(load_config()), event_id)
    found = re.fullmatch(r"/api/public/event/([0-9a-f]{40})", path)
    if method in ("GET", "HEAD") and found:
        return previews.event_page(one_event(found.group(1)), datetime.now(timezone.utc))
    found = re.fullmatch(rf"/api/public/list/({lists.ID})", path)
    if method in ("GET", "HEAD") and found:
        return previews.list_page(lists.public(flags, found.group(1)))
    if method in ("GET", "HEAD") and path.startswith(("/api/public/event/", "/api/public/list/")):
        return previews.nothing_here()  # a link cut short, say
    if method == "POST" and path == "/api/suggest":
        try:
            data = json.loads(body or "{}") if len(body) < 12_000 else None
            if not isinstance(data, dict):
                raise ValueError("that's too long")
            inbox.add(flags, data, datetime.now(timezone.utc))
        except inbox.Full:
            return reply(429, {"error": "The suggestion box is full for today. Please try again tomorrow."})
        except ValueError as error:
            return reply(400, {"error": str(error) if not isinstance(error, json.JSONDecodeError) else "expected a JSON object"})
        return reply(200, {"thanks": True})

    found = re.fullmatch(rf"/api/public/lists/({lists.ID})", path)
    if method == "GET" and found:
        shared = lists.public(flags, found.group(1))
        if shared is None:
            return reply(404, {"error": "This list isn't available. It may have been taken down."})
        response = reply(200, shared)
        response["headers"]["Cache-Control"] = "public, max-age=0, s-maxage=60"  # edits show within a minute
        return response

    found = re.fullmatch(r"/api/feed/(f1\.[A-Za-z0-9_-]+\.\d+\.[A-Za-z0-9_-]+)\.ics", path)
    if method == "GET" and found:
        return calendar_feed(found.group(1), events, flags)

    if method == "POST" and path == "/api/session":
        token = lower.get("authorization", "").removeprefix("Bearer ").strip()
        try:
            if os.environ.get("DEV_USER") and not on_aws():
                who = {"email": os.environ["DEV_USER"], "name": "Me"}
            else:
                who = auth.verify_claims(token, os.environ["GOOGLE_CLIENT_ID"], None)
        except (AuthError, KeyError) as error:
            return reply(401, {"error": str(error) or "not signed in"})
        profile, _ = split_profile(flags.for_user(who["email"]))
        # The daily update emails everyone who hasn't turned that off, so it starts off for those it can't reach.
        wanted = {"name": who["name"], **({} if can_email(who["email"]) else {"emails": False})}
        if any(profile.get(k) != v for k, v in wanted.items()):
            flags.change(who["email"], PROFILE, lambda now: {**(now or {}), **wanted})
        session, expires = auth.make_session(who["email"], who["name"], auth.secret())
        return reply(200, {"session": session, "expires": expires, "user": who["email"], "name": who["name"]})

    try:
        user = signed_in_user(lower)
    except AuthError as error:
        return reply(401, {"error": str(error)})

    if method == "GET" and path == "/api/events":
        mine = personal(user, events, flags)
        return reply(200, {**mine, **listing(events, mine["flags"])})

    if method == "GET" and path == "/api/mine":
        version, text = stored_events.ready(events, shelf, category_list(load_config()), stored_events.UNLISTED)
        mine, now = personal(user, events, flags), datetime.now(timezone.utc)
        marked = [e for e in json.loads(stored_events.unpack(text))["events"] if e["id"] in mine["flags"] and is_upcoming(e, now)]
        return reply(200, {**mine, "version": version, "unlisted": marked})

    if path in ("/api/admin", "/api/admin/clear-new", "/api/sources") or path.startswith(("/api/admin/lists/", "/api/sources/", "/api/reminders", "/api/hand/", "/api/posts", "/api/once", "/api/tag", "/api/suggest/")):
        if not is_admin(user):
            return reply(403, {"error": "only the calendar's owner can do this"})
        if method == "POST" and path == "/api/admin/clear-new":
            try:
                at = json.loads(body or "{}")["at"]
            except (ValueError, KeyError, TypeError):
                return reply(400, {"error": "say which update"})
            health.clear_new(flags, at)
            return reply(200, {"cleared": at})
        found = re.fullmatch(rf"/api/admin/lists/({lists.ID})", path)
        if method == "PUT" and found:
            try:
                lists.block(flags, found.group(1), json.loads(body or "{}")["blocked"] is True)
            except lists.Missing:
                return reply(404, {"error": "no such list"})
            except (ValueError, KeyError, TypeError):
                return reply(400, {"error": "say whether to block it"})
            return reply(200, {"published": lists.published(flags)})
        if not path.startswith("/api/admin"):
            return sources_route(method, path, body, user, events, flags)
        if method == "GET" and path == "/api/admin":
            return reply(200, {"run": health.last_run(flags), "sources": health.overview(flags, load_config()),
                               "published": lists.published(flags)})

    found = re.fullmatch(r"/api/flags/([0-9a-f]{40})", path)
    if method == "PUT" and found:
        event_id = found.group(1)
        event = one_event(event_id)
        if event is None and not flags.one(user, event_id):  # a past one can still lose its marks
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
            if "emails" in change and can_email(user):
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
                    if action == "add" and key in OPPOSITE:
                        other = OPPOSITE[key]
                        profile[other] = [n for n in profile.get(other, []) if name_key(n) != name_key(name)]
            if "address" in change:
                profile["home"] = home
            return {k: v for k, v in profile.items() if v or v is False} or None

        return reply(200, settings(flags.change(user, PROFILE, edit) or {}, user))

    if path == "/api/lists" or path.startswith("/api/lists/"):
        return lists_route(method, path, body, user, events, flags)

    if method == "GET" and path == "/api/history":
        _, mine = split_profile(flags.for_user(user))
        been = [{"id": k, **f["event"]} for k, f in mine.items() if f.get("event")]
        return reply(200, {"events": sorted(been, key=lambda e: e["start"], reverse=True)})

    return reply(404, {"error": "not found"})


def lists_route(method: str, path: str, body: str, user: str, events, flags) -> dict:
    """My lists. Every answer has all of them, as they now are."""
    found = re.fullmatch(rf"/api/lists/({lists.ID})", path)
    now, made = datetime.now(timezone.utc), None
    try:
        data = json.loads(body or "{}")
        if not isinstance(data, dict):
            raise ValueError("expected a JSON object")
        if method == "POST" and path == "/api/lists":
            name = str(split_profile(flags.for_user(user))[0].get("name") or "")
            made = lists.create(flags, user, (name.split() or [""])[0][:60], data, events, now)
        elif method == "PUT" and found:
            lists.change(flags, user, found.group(1), data, events, now)
        elif method == "DELETE" and found:
            lists.delete(flags, user, found.group(1))
        elif method != "GET" or path != "/api/lists":
            return reply(404, {"error": "not found"})
    except lists.Missing:
        return reply(404, {"error": "no such list"})
    except json.JSONDecodeError:
        return reply(400, {"error": "expected a JSON object"})
    except ValueError as error:
        return reply(400, {"error": str(error)})
    return reply(200, {"lists": lists.mine(flags, user), **({"id": made} if made else {})})


def calendar_feed(token: str, events, flags) -> dict:
    """No sign-in header here (calendar apps can't send one); the signed link is the key."""
    try:
        user, version = auth.read_feed_token(token, auth.secret())
    except AuthError:
        return reply(404, {"error": "not found"})
    profile, mine = split_profile(flags.for_user(user))
    if version != int(profile.get("feed_version", 0)):
        return reply(404, {"error": "this link was replaced; copy the new one from your Profile"})
    now = datetime.now(timezone.utc)
    stored = events.load()
    wanted = []
    for event_id, flag in mine.items():
        if not (flag.get("star") or flag.get("going")):
            continue
        item = stored.get(event_id) or ({"id": event_id, **flag["event"]} if flag.get("event") else None)
        if item and item["start"][:10] >= (now - timedelta(days=60)).date().isoformat():
            wanted.append(item)
    body = personal_feed.feed(sorted(wanted, key=lambda i: i["start"]), "Go Do Something", now)
    return {"statusCode": 200, "body": body, "headers": {
        "Content-Type": "text/calendar; charset=utf-8", "Cache-Control": "private, max-age=900"}}


COLLECT_BY = 21  # seconds; the API has 29 in all, and locating and saving come after


def in_time(work, seconds: float):
    """What work() returns, or None if it isn't done in time."""
    done = queue.Queue()
    threading.Thread(target=lambda: done.put(work()), daemon=True).start()
    try:
        return done.get(timeout=max(0.1, seconds))
    except queue.Empty:
        return None


def sources_route(method: str, path: str, body: str, user: str, events, flags) -> dict:
    config = load_config()
    config["tags"] = category_fixes.load(flags)
    now = datetime.now(timezone.utc)
    try:
        data = json.loads(body or "{}")
        if not isinstance(data, dict):
            raise ValueError
    except ValueError:
        return reply(400, {"error": "expected a JSON object"})

    if method == "GET" and path == "/api/sources":
        categories = [{"key": k, "name": c["name"], "group": c["group"]} for k, c in category_list(config).items()]
        return reply(200, {**added_sources.listing(flags), "hand": added_sources.hand_events(flags, config),
                           "once": posts.listing(flags), "categories": categories, "inbox": inbox.listing(flags)})

    def already(*urls) -> str | None:
        """The source that already reads one of these addresses, if any."""
        def norm(u):
            return re.sub(r"^(https?|webcal)://(www\.)?", "", str(u or "")).rstrip("/").lower()
        wanted = {norm(u) for u in urls if u}
        hosts = {w.split("/")[0] for w in wanted}
        for name, s in {**added_sources.web_sources(flags, config), **config["sources"]}.items():
            if s.get("type") == "weekly":
                continue
            if wanted & {norm(u) for u in (s.get("url"), s.get("feed"), *s.get("pages", [])) if u}:
                return name
            if s.get("site") and norm(s["site"]) in hosts:  # the whole site is one calendar
                return name
        return None

    def checked(url: str, seconds: float) -> dict:
        taken = already(url)
        found = {"ok": False, "url": url} if taken else added_sources.check(url, now, seconds)
        taken = taken or already(found["url"], found.get("site"), found.get("feed"))
        return {**found, "ok": False, "reason": f"this page is already a source ({taken})"} if taken else found

    if method == "POST" and path == "/api/sources/check":
        try:
            return reply(200, checked(str(data.get("url") or "").strip(), 16))
        except added_sources.Unsafe as error:
            return reply(400, {"error": str(error)})

    if method == "POST" and path == "/api/sources":
        began = time.monotonic()
        if data.get("type") != "weekly":
            try:
                found = checked(str(data.get("url") or "").strip(), 11)
            except added_sources.Unsafe as error:
                return reply(400, {"error": str(error)})
            if not found["ok"]:
                return reply(400, {"error": found["reason"]})
            # How to read it comes from this check, not from what the browser sent.
            data.update({k: found.get(k) for k in ("type", "url", "site", "feed")})
        try:
            key, settings = added_sources.add_source(flags, config, data, user, now)
        except (ValueError, added_sources.Unsafe) as error:
            return reply(400, {"error": str(error)})
        config["sources"][key] = settings
        fetching.reset()  # read the pages afresh, not as they were at an earlier check
        result = in_time(lambda: run_source(key, config, Window(now, config.get("horizon_days", 270))),
                         COLLECT_BY - (time.monotonic() - began))
        if result is None:  # it's saved; the daily sync has time for slow sites
            return reply(200, {"id": f"source:{key}", "collected": 0, "error": "", "later": True})
        if result.ok:
            locate(result.events, config, get_places())
            save(events, config, [result], now, only={key})
        health.record([result], flags, now, {})
        return reply(200, {"id": f"source:{key}", "collected": len(result.events), "error": result.error})

    if method == "POST" and path == "/api/reminders":
        try:
            return reply(200, added_sources.add_reminder(flags, data, user, now))
        except ValueError as error:
            return reply(400, {"error": str(error)})

    if method == "POST" and path == "/api/tag":
        category = data.get("category")
        if category != "" and category not in config["categories"]:
            return reply(400, {"error": "pick a category"})
        try:
            ids = category_fixes.correct(events, flags, config, str(data.get("id") or ""), category, user, now)
        except LookupError as error:
            return reply(404, {"error": str(error)})
        return reply(200, {"ids": ids})

    if method == "POST" and path == "/api/posts":
        text = str(data.get("text") or "").strip()
        if not text:
            return reply(400, {"error": "paste the post's text first"})
        known = {}  # venue name -> its fullest listing
        for e in events.load().values():
            name = e["venue"].split(",")[0].strip().lower()
            if e.get("status") == "active" and len(e["venue"]) > len(known.get(name, "")):
                known[name] = e["venue"]
        drafts = posts.read_post(text, now.astimezone(TZ).date(), list(known.values()), posts.spots(flags))
        for d in drafts:
            words = Event("", "", d["title"], now, d["venue"], "", text=d["details"])
            d["category"] = categorise(words, {"classify": True, "category": "other"}, config)
        return reply(200, {"drafts": drafts})

    found = re.fullmatch(r"/api/once(?:/([0-9]{8}-[0-9a-f]{8}))?", path)
    if found and method in (("PUT", "DELETE") if found.group(1) else ("POST",)):
        item_id = found.group(1)
        if item_id and item_id not in posts.items(flags):
            return reply(404, {"error": "no such event"})
        if method == "DELETE":
            flags.put(added_sources.SITE, f"once:{item_id}", None)
        else:
            try:
                details = posts.one_time_details(data, config)
            except ValueError as error:
                return reply(400, {"error": str(error)})
            if details["date"] < now.astimezone(TZ).date().isoformat():
                return reply(400, {"error": "that date has passed"})
            item_id = posts.store(flags, item_id, details, user, now)
            posts.remember_spot(flags, data.get("handle"), details)
        config["sources"] = added_sources.all_sources(flags, config)
        result = SourceResult(posts.SOURCE, events=[])
        if posts.SOURCE in config["sources"]:
            result = run_source(posts.SOURCE, config, Window(now, config.get("horizon_days", 270)))
            if result.ok:
                locate(result.events, config, get_places())
                health.record([result], flags, now, {})
        save(events, config, [result], now, only={posts.SOURCE})
        return reply(200, {"id": item_id, "error": result.error})

    found = re.fullmatch(r"/api/hand/([A-Za-z0-9_-]+)(/reset|/still-on)?", path)
    if found and (method, found.group(2)) in (("PUT", None), ("DELETE", None), ("POST", "/reset"), ("POST", "/still-on")):
        key, item = found.group(1), f"edit:{found.group(1)}"
        current = next((h for h in added_sources.hand_events(flags, config) if h["key"] == key), None)
        if current is None:
            return reply(404, {"error": "no such weekly event"})
        if found.group(2) == "/still-on":
            flags.put(added_sources.SITE, f"checked:{key}", {"at": now.isoformat(timespec="seconds")})
            return reply(200, {})
        if method == "PUT":
            try:
                change = added_sources.weekly_details(data, config, known_url=current["url"])
            except (ValueError, added_sources.Unsafe) as error:
                return reply(400, {"error": str(error)})
            flags.put(added_sources.SITE, item, {**change, "edited_by": user, "edited_at": now.isoformat(timespec="seconds")})
        elif method == "POST":
            flags.put(added_sources.SITE, item, None)
        elif current["built_in"]:  # it's in config.toml, so remember that it's off
            flags.change(added_sources.SITE, item, lambda old: {**(old or {}), "off": True})
        else:
            for kind in ("source", "edit", "checked"):
                flags.put(added_sources.SITE, f"{kind}:{key}", None)
        config["sources"] = added_sources.all_sources(flags, config)
        if key in config["sources"]:
            result = run_source(key, config, Window(now, config.get("horizon_days", 270)))
            if not result.ok:
                return reply(200, {"collected": 0, "error": result.error})
            locate(result.events, config, get_places())
            health.record([result], flags, now, {})
        else:
            result = SourceResult(key, events=[])
        save(events, config, [result], now, only={key})
        return reply(200, {"collected": sum(e.timed for e in result.events), "error": ""})

    found = re.fullmatch(r"/api/suggest/(\d{14}-[0-9a-f]{8})", path)
    if method == "DELETE" and found:
        flags.put(inbox.INBOX, found.group(1), None)
        return reply(200, {"removed": found.group(1)})

    found = re.fullmatch(r"/api/sources/((?:source|reminder):[a-z0-9-]+)", path)
    if method == "DELETE" and found:
        item_id = found.group(1)
        if item_id not in flags.for_user(added_sources.SITE):
            return reply(404, {"error": "not found"})
        flags.put(added_sources.SITE, item_id, None)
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
