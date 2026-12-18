"""My stars, hides and "going" marks, one item per (user, event).

When an event is marked "going", a copy of its details is kept on the flag, so
the "been to" history survives after the event itself expires.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

LOCAL = Path(__file__).resolve().parent.parent / ".data" / "flags.json"
FIELDS = ("star", "hide", "going")
SNAPSHOT = ("title", "start", "end", "all_day", "venue", "category_name", "url")


class LocalFlags:
    def __init__(self, path: Path = LOCAL):
        self.path = path

    def _all(self) -> dict:
        return json.loads(self.path.read_text()) if self.path.exists() else {}

    def for_user(self, user: str) -> dict[str, dict]:
        return self._all().get(user, {})

    def everyone(self) -> dict[str, dict[str, dict]]:
        return self._all()

    def put(self, user: str, event_id: str, flag: dict | None) -> None:
        data = self._all()
        mine = data.setdefault(user, {})
        if flag:
            mine[event_id] = flag
        else:
            mine.pop(event_id, None)
        self.path.parent.mkdir(exist_ok=True)
        self.path.write_text(json.dumps(data, indent=1))


class DynamoFlags:
    def __init__(self, table_name: str, table=None):
        if table is None:
            import boto3

            table = boto3.resource("dynamodb").Table(table_name)
        self.table = table

    def for_user(self, user: str) -> dict[str, dict]:
        from boto3.dynamodb.conditions import Key

        items, query = [], {"KeyConditionExpression": Key("user").eq(user)}
        while True:
            page = self.table.query(**query)
            items += page["Items"]
            if "LastEvaluatedKey" not in page:
                break
            query["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        return {i["event_id"]: {k: v for k, v in i.items() if k not in ("user", "event_id")} for i in items}

    def everyone(self) -> dict[str, dict[str, dict]]:
        """Every user's flags. The table is small: a few people, a few hundred marks."""
        found, scan = {}, {}
        while True:
            page = self.table.scan(**scan)
            for i in page["Items"]:
                found.setdefault(i["user"], {})[i["event_id"]] = {
                    k: v for k, v in i.items() if k not in ("user", "event_id")}
            if "LastEvaluatedKey" not in page:
                return found
            scan["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def put(self, user: str, event_id: str, flag: dict | None) -> None:
        if flag:
            item = {"user": user, "event_id": event_id, **flag}
            self.table.put_item(Item={k: v for k, v in item.items() if v is not None})
        else:
            self.table.delete_item(Key={"user": user, "event_id": event_id})


def get_flags():
    table = os.environ.get("FLAGS_TABLE")
    return DynamoFlags(table) if table else LocalFlags()


def updated(current: dict | None, change: dict, event: dict | None) -> dict | None:
    """Apply a change like {"star": true} to a flag; None means nothing left to keep."""
    flag = {**(current or {})}
    for field in FIELDS:
        if field in change:
            flag[field] = bool(change[field])
    if "note" in change:
        flag["note"] = str(change["note"])[:500]
    if flag.get("going") and event:
        flag["event"] = {k: event.get(k) for k in SNAPSHOT}
    if not flag.get("going"):
        flag.pop("event", None)
    flag = {k: v for k, v in flag.items() if v}
    return flag or None
