from __future__ import annotations

import os
import sys
from collections import Counter
from datetime import datetime, timezone

from .collect import collect, load_config
from .google import Calendar
from .store import get_store
from .sync import sync


def load_keys(store) -> None:
    keys = store.read("keys") or {}
    if keys.get("ticketmaster"):
        os.environ["TICKETMASTER_API_KEY"] = keys["ticketmaster"]


def summarise(results) -> str:
    lines = []
    for r in results:
        note = f"FAILED: {r.error}" if r.error else f"skipped: {r.skipped}" if r.skipped else ""
        lines.append(f"{r.name:<14}{note or f'{len(r.events)} events'}")
    return "\n".join(lines)


def run() -> tuple[str, bool]:
    """Collect and publish. Returns a summary and whether anything failed."""
    config, store, now = load_config(), get_store(), datetime.now(timezone.utc)
    login = store.read("google")
    if not login:
        raise RuntimeError("No Google login found. Run scripts/authorize.py first.")
    load_keys(store)
    api = Calendar(login)
    results = collect(config, now)
    counts = sync(api, store, config, results, now)
    report = summarise(results) + "\n\n" + ", ".join(f"{k}: {v}" for k, v in counts.items())
    return report, any(r.error for r in results)


def handler(event, context):
    report, failed = run()
    print(report)
    topic = os.environ.get("ALERT_TOPIC")
    if failed and topic:
        import boto3

        boto3.client("sns").publish(
            TopicArn=topic,
            Subject="Social calendar: a source needs attention",
            Message=report + "\n\nEvents already on your calendar from failed sources were kept.",
        )
    return {"failed": failed}


def preview(names: list[str]) -> None:
    config = load_config()
    unknown = set(names) - set(config["sources"])
    if unknown:
        sys.exit(f"Unknown source: {', '.join(sorted(unknown))}")
    if names:
        config["sources"] = {n: config["sources"][n] for n in names}
    load_keys(get_store())
    results = collect(config, datetime.now(timezone.utc))
    events = sorted((e for r in results for e in r.events), key=lambda e: (e.day, str(e.start)))
    for e in events:
        time = e.start.strftime("%-I:%M%p").lower() if e.timed else "time TBD"
        star = "*" if e.favorite else " "
        print(f"{e.day:%a %b %d %Y}  {time:>8} {star} {e.category:<8} {e.title[:60]:<60}  {e.venue.split(',')[0]}")
    print("\n" + summarise(results))
    print("\n" + ", ".join(f"{k}: {v}" for k, v in Counter(e.category for e in events).items()))


if __name__ == "__main__":
    command, *rest = sys.argv[1:] or ["preview"]
    if command == "preview":
        preview(rest)
    elif command == "sync":
        text, bad = run()
        print(text)
        sys.exit(bad)
    else:
        sys.exit("Use: preview [source...] | sync")
