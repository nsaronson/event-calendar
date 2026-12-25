"""The email about a sync: problems first, then a few quiet lines about the rest."""
from __future__ import annotations

import re
from collections import Counter
from datetime import date, datetime

from ..model import TZ

LIST_NEW = 8   # new events named before "and N more"
NAMES = {"ica": "ICA", "mgm-music-hall": "MGM Music Hall", "scullers": "Scullers Jazz Club", "trivia": "TriviaNearMe", "one-time": "One-time events",
         "american-rep": "American Repertory Theater", "handel-haydn": "Handel and Haydn", "somerville-city": "City of Somerville",
         "cambridge-library": "Cambridge Public Library", "somerville-library": "Somerville Public Library",
         "bruins-ticketmaster": "Bruins (Ticketmaster)"}


def label(source: str) -> str:
    return NAMES.get(source) or source.removeprefix("web-").replace("-", " ").title().replace(" Of ", " of ").replace(" In ", " in ")


def count(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def explain(error: str) -> str:
    """An error in plain words; anything unfamiliar is passed on as it is."""
    found = re.search(r"HTTP Error (\d+)", error)
    if found:
        code = int(found.group(1))
        meaning = {401: "Its website refused the request", 403: "Its website refused the request",
                   404: "Its events page wasn't found; it may have moved",
                   429: "Its website asked us to slow down", 504: "Its website took too long to answer",
                   }.get(code) or ("Its website is having problems" if code >= 500 else "Its website gave an error")
        return f"{meaning} (error {code})."
    if re.search(r"timed out|TimeoutError", error, re.I):
        return "Its website took too long to answer."
    if error.startswith("URLError"):
        return f"Its website couldn't be reached ({error.split(': ', 1)[-1]})."
    return error[:1].upper() + error[1:].rstrip(".") + "."


def short_day(day: date) -> str:
    return f"{day:%a, %b} {day.day}"


def event_day(item: dict) -> date:
    if item["all_day"]:
        return date.fromisoformat(item["start"][:10])
    return datetime.fromisoformat(item["start"]).astimezone(TZ).date()


def summarize(results, counts: Counter, new: list[dict], kept: Counter, total: int, known: dict[str, dict],
              mail_error: str = "") -> dict:
    """What happened in a sync, for the email and the Dashboard page. `new` is the
    events of shows not seen before, `kept` the upcoming events showing per
    source, `total` all of them, `known` the saved source health."""
    worked = [r for r in results if r.ok]
    problems = []
    for r in results:
        if r.error:
            last = known.get(r.name, {}).get("last_ok")
            when = (f"Last worked {short_day(datetime.fromisoformat(last).astimezone(TZ).date())}."
                    if last else "It hasn't worked yet.")
            showing = kept[r.name]
            problems.append({"name": label(r.name), "what": explain(r.error), "more": f"{when} " + (
                f"Still showing {count(showing, 'saved event')}." if showing else "It has no events on the site.")})
    if mail_error:
        problems.append({"name": "Emails about changed plans", "what": f"Some may not have been sent: {mail_error}", "more": ""})
    moved = [f"{counts[k]:,} {word}" for k, word in
             (("added", "added"), ("updated", "updated"), ("back", "back on"), ("gone", "no longer listed")) if counts[k]]
    # A show with several new dates is one line.
    shows: dict[tuple, list[dict]] = {}
    for item in sorted(new, key=lambda i: i["start"]):
        shows.setdefault((item["title"], item["venue"].split(",")[0]), []).append(item)
    lines = []
    for (title, venue), dates in list(shows.items())[:LIST_NEW]:
        more = f" (+{count(len(dates) - 1, 'more date')})" if len(dates) > 1 else ""
        title = title if len(title) <= 70 else title[:67].rstrip() + "..."
        lines.append(f"{title}, {venue}, {short_day(event_day(dates[0]))}{more}")
    reasons: dict[str, list[str]] = {}
    for r in results:
        if not r.error and not r.ok:
            reasons.setdefault(r.skipped or "skipped", []).append(label(r.name))
    return {
        "problems": problems,
        "updated": f"{count(len(worked), 'source')} updated normally. {count(total, 'upcoming event')} on the site.",
        "changes": "Since the last run: " + (", ".join(moved) if moved else "no changes") + ".",
        "new": lines, "new_more": max(0, len(shows) - LIST_NEW),
        "quiet": [label(r.name) for r in worked if not r.events],
        "skipped": [f"Not set up ({reason}): {', '.join(names)}." for reason, names in reasons.items()],
    }


def email(found: dict, site: str = "") -> tuple[str, str]:
    """(subject, body)"""
    problems, lines = found["problems"], []
    if problems:
        lines += [f"NEEDS A LOOK ({len(problems)})", ""]
        for p in problems:
            lines += [p["name"], f"  {p['what']}", *([f"  {p['more']}"] if p["more"] else []), ""]
        lines.append("EVERYTHING ELSE")
    else:
        lines.append("ALL GOOD")
    lines += ["", found["updated"], found["changes"]]
    if found["new"]:
        lines += ["", "New events", *(f"  - {n}" for n in found["new"])]
        if found["new_more"]:
            lines.append(f"  ...and {found['new_more']} more")
    if found["quiet"]:
        lines += ["", f"Nothing listed right now: {', '.join(found['quiet'])}."]
    lines += found["skipped"]
    if site:
        lines += ["", site]
    if len(problems) == 1:
        subject = f"Go Do Something: {problems[0]['name']} needs a look"
    elif problems:
        subject = f"Go Do Something: {len(problems)} things need a look"
    else:
        subject = "Go Do Something: all good"
    return subject[:99], "\n".join(lines)
