"""How each source did on recent runs, and a guard against half-broken sites.

A source that suddenly finds far fewer events than usual (a redesign that
breaks half the page) is treated as failing: its saved events are kept and an
alert goes out. If the lower number holds for three runs in a row, it's taken
as real (a season ending, a quiet month) and accepted.
"""
from __future__ import annotations

import json
from datetime import datetime
from statistics import median

SITE = "_site"
PREFIX = "health:"
LAST_RUN = "run:last"
KEEP = 7             # recent successful counts remembered
DROP = 0.4           # below 40% of the usual count is suspicious
MIN_USUAL = 10       # too few events to judge below this
ACCEPT_AFTER = 3     # runs in a row at the lower level before believing it


def load(flags) -> dict[str, dict]:
    return {k[len(PREFIX):]: v for k, v in flags.for_user(SITE).items() if k.startswith(PREFIX)}


def guard(results, flags, config: dict) -> dict[str, int]:
    """Turn sudden drops into failures. Returns {source: events found} for those."""
    known, held = load(flags), {}
    for result in results:
        source = config["sources"].get(result.name, {})
        past = [int(c) for c in known.get(result.name, {}).get("counts", [])]
        if not result.ok or source.get("allow_empty") or len(past) < 3:
            continue
        usual = median(past)
        drops = int(known.get(result.name, {}).get("drops", 0))
        if usual >= MIN_USUAL and len(result.events) < DROP * usual and drops + 1 < ACCEPT_AFTER:
            held[result.name] = len(result.events)
            result.error = (f"found {len(result.events)} events, usually about {usual:.0f}; "
                            "kept the saved ones (accepted if it stays this low for 3 days)")
            result.events = []
    return held


def record(results, flags, now: datetime, held: dict[str, int]) -> None:
    known = load(flags)
    when = now.isoformat(timespec="seconds")
    for result in results:
        item = dict(known.get(result.name, {}))
        item["last_run"] = when
        if result.ok:
            item.update(last_ok=when, count=len(result.events), error="", skipped="", drops=0,
                        counts=[*[int(c) for c in item.get("counts", [])], len(result.events)][-KEEP:])
        elif result.name in held:
            item.update(error=result.error, drops=int(item.get("drops", 0)) + 1, last_count=held[result.name])
        else:
            item.update(error=result.error, skipped=result.skipped)
        flags.put(SITE, PREFIX + result.name, item)


def record_run(flags, now: datetime, found: dict) -> None:
    """Keep the last sync's summary for the Dashboard page. Saved as text, so it
    comes back the same from DynamoDB as from a local file."""
    flags.put(SITE, LAST_RUN, {"at": now.isoformat(timespec="seconds"), "found": json.dumps(found)})


def last_run(flags) -> dict | None:
    item = flags.for_user(SITE).get(LAST_RUN)
    if not item:
        return None
    found = {"at": item["at"], **json.loads(item["found"])}
    return {**found, "new": [], "new_more": 0} if item.get("new_cleared") else found


def clear_new(flags, at: str) -> None:
    """Empty the list of new shows until the next sync. `at` is the update being
    looked at, so one that has just finished isn't cleared unseen."""
    flags.change(SITE, LAST_RUN, lambda item: {**item, "new_cleared": True} if item and item["at"] == at else item)


def overview(flags, config: dict) -> list[dict]:
    from ..website.added_sources import all_sources, hand_events
    from .sync_email import explain, label

    known = load(flags)
    names = all_sources(flags, config)
    typed = {k.split(":", 1)[1]: v.get("name") for k, v in flags.for_user(SITE).items() if k.startswith("source:")}
    typed.update({h["key"]: h["title"] for h in hand_events(flags, config) if not h["built_in"]})
    rows = []
    for name in names:
        item = known.get(name, {})
        status = ("never run" if not item else "skipped" if item.get("skipped")
                  else "failing" if item.get("error") else "ok")
        rows.append({"name": name, "label": typed.get(name) or label(name), "status": status, "count": int(item.get("count", 0)),
                     "last_ok": item.get("last_ok"), "last_run": item.get("last_run"),
                     "problem": explain(item["error"]) if item.get("error") else item.get("skipped") or ""})
    return rows
