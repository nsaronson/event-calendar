"""One-time copy of this computer's data (.data/) to the AWS tables.

Copies your stars, hides, "going" history, settings (home address, hidden
venues), sources and reminders added on the site, source health, saved events
and the venue-location cache. Existing items in AWS with the same key are
overwritten; nothing else is deleted. Test-mode data (…@localhost) is skipped.

Usage: ./scripts/copy-local-data.sh
"""
import json
import sys
import uuid
from decimal import Decimal
from pathlib import Path

import boto3

events_table, flags_table, prefix = sys.argv[1:4]
data = Path(__file__).resolve().parent.parent / ".data"
dynamo = boto3.resource("dynamodb")


def load(name):
    path = data / name
    return json.loads(path.read_text(), parse_float=Decimal) if path.exists() else None


def clean(item):
    return {k: v for k, v in item.items() if v is not None}


events = load("events.json") or []
with dynamo.Table(events_table).batch_writer() as batch:
    for item in events:
        batch.put_item(Item=clean(item))
print(f"events: {len(events)}")

marks = 0
with dynamo.Table(flags_table).batch_writer() as batch:
    for user, items in (load("flags.json") or {}).items():
        if user.endswith("@localhost"):
            continue
        for event_id, flag in items.items():
            batch.put_item(Item=clean({"user": user, "event_id": event_id, **flag}))
            marks += 1
# The site's stored list of events is out of date now (social_calendar/storage/public_events.py).
dynamo.Table(flags_table).put_item(Item={"user": "_events", "event_id": "mark", "at": uuid.uuid4().hex})
print(f"stars, settings, sources and reminders: {marks}")

places = (data / "places.json")
if places.exists():
    text = json.dumps(json.loads(places.read_text()), separators=(",", ":"))
    boto3.client("ssm").put_parameter(Name=f"{prefix}/places", Value=text, Type="String",
                                      Tier="Advanced" if len(text) > 4000 else "Standard", Overwrite=True)
    print("venue locations copied")
