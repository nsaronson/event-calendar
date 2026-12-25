from __future__ import annotations

import json
import os
import time
import sys
from collections import Counter
from datetime import datetime, timezone

from .collecting import health, sync_email
from .collecting.collect import Deduper, category_list, collect, collect_each, load_config, turn
from .model import TZ
from .storage import public_events
from .storage.events import add_abouts, get_store, is_upcoming, save
from .storage.flags import get_flags
from .storage.keys import read_keys
from .storage.places import get_places, locate
from .website import category_fixes, change_email
from .website.added_sources import SITE, all_sources


LIVE_STACK, LIVE_REGION = "social-calendar", "us-east-1"  # as in scripts/deploy.sh


def load_keys() -> None:
    keys = read_keys()
    if keys.get("ticketmaster"):
        os.environ["TICKETMASTER_API_KEY"] = keys["ticketmaster"]
    if keys.get("eventbrite"):
        os.environ["EVENTBRITE_API_KEY"] = keys["eventbrite"]
    if keys.get("serpapi"):
        os.environ["SERPAPI_API_KEY"] = keys["serpapi"]


def summarise(results) -> str:
    lines = []
    for r in results:
        note = f"FAILED: {r.error}" if r.error else f"skipped: {r.skipped}" if r.skipped else f"{len(r.events)} events"
        note += f"  ({r.seconds:.0f}s)" if r.seconds >= 5 else ""
        lines.append(f"{r.name:<21}{note}")
    return "\n".join(lines)


def full_config() -> dict:
    """config.toml plus what was added or edited on the website (config.toml wins on a clash)."""
    config = load_config()
    flags = get_flags()
    config["sources"] = all_sources(flags, config)
    config["tags"] = category_fixes.load(flags)
    return config


def run() -> tuple[str, str, bool]:
    """Collect and save. Each source is saved as soon as it's done, so the
    website shows new events while slower sources are still running, and
    what's already saved stays visible throughout. Returns the digest's
    subject and text, and whether anything failed."""
    config, now = full_config(), datetime.now(timezone.utc)
    load_keys()
    flags, places = get_flags(), get_places()
    store = public_events.Marked(get_store(), flags.shelf())
    existing = store.load()  # read once; save() keeps it current
    def show(e):
        return e["title"], e["venue"]

    before, known_shows = set(existing), {show(e) for e in existing.values()}
    # Things a source remembers between runs (e.g. Goofs show titles).
    site = flags.for_user(SITE)
    remembered = {}
    for name, source in config["sources"].items():
        remembered[name] = dict(site.get(f"memory:{name}", {}).get("data", {}))
        source["_memory"] = json.loads(json.dumps(remembered[name]))
    dedupe = Deduper()
    counts, located, changes, results, later = Counter(), Counter(), [], [], []
    merged = 0

    def finish(result):
        nonlocal merged
        located.update(locate(result.events, config, places))
        merged += dedupe.add(result)
        held = health.guard([result], flags, config)
        counts.update(save(store, config, [result], now, only={result.name}, changes=changes, existing=existing))
        health.record([result], flags, now, held)
        memory = config["sources"][result.name].get("_memory")
        if result.ok and memory != remembered.get(result.name):
            flags.put(SITE, f"memory:{result.name}", {"data": memory})
        results.append(result)
        status = result.error or result.skipped or f"{len(result.events)} events"
        word = "FAILED" if result.error else "skipped" if result.skipped else "saved"
        print(f"{word:<8}{result.name}: {status} ({result.seconds:.0f}s)", flush=True)

    for result in collect_each(config, now):
        # Backups and listing sites wait until the venues' own sites are in, so
        # duplicates keep the same version every day.
        (later.append if turn(result, config) else finish)(result)
    order = list(config["sources"])
    for result in sorted(later, key=lambda r: (turn(r, config), order.index(r.name))):
        finish(result)
    add_abouts(store, dedupe.described, existing)
    try:
        public_events.build(store, flags.shelf(), category_list(config))
    except Exception as error:  # the first visitor makes it instead
        print(f"warning: couldn't make the list: {type(error).__name__}: {error}")
    results.sort(key=lambda r: order.index(r.name))
    mail_error = ""
    try:
        emailed = change_email.send_all(changes, flags)
    except Exception as error:  # a mail problem must not hide the collection report
        emailed, mail_error = "failed", f"{type(error).__name__}: {error}"
    print(f"locations: {located['found']} found, {located['missing']} missing; "
          f"duplicates merged: {merged}; change emails: {emailed}", flush=True)
    showing = [e for e in existing.values() if e.get("status") == "active" and is_upcoming(e, now)]
    found = sync_email.summarize(
        results, counts, [e for e in showing if e["id"] not in before and show(e) not in known_shows],
        Counter(e["source"] for e in showing), len(showing), health.load(flags),
        mail_error)
    health.record_run(flags, now, found)
    subject, text = sync_email.email(found, os.environ.get("SITE_URL", ""))
    return subject, text, bool(mail_error) or any(r.error for r in results)


def handler(event, context):
    subject, text, failed = run()
    print(f"\n{subject}\n\n{text}")
    topic = os.environ.get("ALERT_TOPIC")
    if failed and topic:
        import boto3

        boto3.client("sns").publish(
            TopicArn=topic,
            Subject=subject.encode("ascii", "ignore").decode(),  # SNS takes only plain characters here
            Message=text,
        )
    return {"failed": failed}


def live_flags():
    """The hosted site's flags table, found through its CloudFormation stack.
    Only ever read from here."""
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError

    from .storage.flags import DynamoFlags

    try:
        session = boto3.Session(region_name=LIVE_REGION)
        outputs = session.client("cloudformation").describe_stacks(StackName=LIVE_STACK)["Stacks"][0]["Outputs"]
        table = next(o["OutputValue"] for o in outputs if o["OutputKey"] == "FlagsTable")
        return DynamoFlags(table, session.resource("dynamodb").Table(table))
    except (BotoCoreError, ClientError) as error:
        sys.exit(f"Couldn't read the hosted site's list from AWS: {error}")


def reminders(live: bool = False) -> None:
    """Print the sources and reminders added on the website (this computer's
    copy, or with `live` the hosted site's)."""
    flags = live_flags() if live else get_flags()
    items = {k: v for k, v in flags.for_user(SITE).items() if k.startswith(("source:", "reminder:"))}
    for key, item in sorted(items.items(), key=lambda kv: kv[1].get("added_at", "")):
        kind = "SOURCE  " if key.startswith("source:") else "REMINDER"
        print(f"{kind} {item.get('added_at', '')[:10]}  {item.get('name') or '-'}")
        for field in ("type", "url", "site", "feed", "venue", "note"):
            if item.get(field):
                print(f"           {field}: {item[field]}")
    if not items:
        print(f"Nothing added on the {'hosted' if live else 'local'} website yet.")


def preview(names: list[str]) -> None:
    config = full_config()
    unknown = set(names) - set(config["sources"])
    if unknown:
        sys.exit(f"Unknown source: {', '.join(sorted(unknown))}")
    if names:
        config["sources"] = {n: config["sources"][n] for n in names}
    load_keys()
    results = collect(config, datetime.now(timezone.utc))
    events = sorted((e for r in results for e in r.events), key=lambda e: (e.day, str(e.start)))
    for e in events:
        time = e.start.astimezone(TZ).strftime("%-I:%M%p").lower() if e.timed else "all day" if e.end else "no time"
        star = "*" if e.favorite else " "
        print(f"{e.day:%a %b %d %Y}  {time:>8} {star} {e.category:<8} {e.title[:60]:<60}  {e.venue.split(',')[0]}")
    print("\n" + summarise(results))
    print("\n" + ", ".join(f"{k}: {v}" for k, v in Counter(e.category for e in events).items()))


if __name__ == "__main__":
    command, *rest = sys.argv[1:] or ["preview"]
    if command == "preview":
        preview(rest)
    elif command == "reminders":
        reminders(live="--live" in rest)
    elif command == "sync":
        subject, text, bad = run()
        print(f"\n{subject}\n\n{text}")
        sys.exit(bad)
    else:
        sys.exit("Use: preview [source...] | sync | reminders [--live]")
