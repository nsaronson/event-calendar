from __future__ import annotations

import os
import sys
from collections import Counter
from datetime import datetime, timezone

from .collect import collect, load_config
from .events import get_store, save
from .geo import get_places, locate
from .store import read_keys


def load_keys() -> None:
    keys = read_keys()
    if keys.get("ticketmaster"):
        os.environ["TICKETMASTER_API_KEY"] = keys["ticketmaster"]


def summarise(results) -> str:
    lines = []
    for r in results:
        note = f"FAILED: {r.error}" if r.error else f"skipped: {r.skipped}" if r.skipped else ""
        lines.append(f"{r.name:<20}{note or f'{len(r.events)} events'}")
    return "\n".join(lines)


def run() -> tuple[str, bool]:
    """Collect and save. Returns a summary and whether anything failed."""
    config, now = load_config(), datetime.now(timezone.utc)
    load_keys()
    results = collect(config, now)
    located = locate([e for r in results for e in r.events], config, get_places())
    counts = save(get_store(), config, results, now)
    report = (
        summarise(results)
        + "\n\n" + ", ".join(f"{k}: {v}" for k, v in counts.items())
        + f"\nlocations: {located['found']} found, {located['missing']} missing"
    )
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
            Message=report + "\n\nEvents already saved from failed sources were kept.",
        )
    return {"failed": failed}


def preview(names: list[str]) -> None:
    config = load_config()
    unknown = set(names) - set(config["sources"])
    if unknown:
        sys.exit(f"Unknown source: {', '.join(sorted(unknown))}")
    if names:
        config["sources"] = {n: config["sources"][n] for n in names}
    load_keys()
    results = collect(config, datetime.now(timezone.utc))
    events = sorted((e for r in results for e in r.events), key=lambda e: (e.day, str(e.start)))
    for e in events:
        time = e.start.strftime("%-I:%M%p").lower() if e.timed else "all day"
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
