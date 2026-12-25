"""My saves (`star`), hides, "going" marks, likes and dislikes, one item per (user, event).

When an event is marked "going", a copy of its details is kept on the flag, so
the "been to" history survives after the event itself expires. Whatever says something
about taste keeps the show, venue and category (`about`) for the same reason.
"""
from __future__ import annotations

import fcntl
import json
import os
import shutil
import unicodedata
from contextlib import contextmanager
from datetime import date
from pathlib import Path

KEYS = ("user", "event_id", "rev")  # DynamoDB bookkeeping, not part of a flag
LOCAL = Path(__file__).resolve().parent.parent.parent / ".data" / "flags.json"
FIELDS = ("star", "hide", "going", "like", "dislike")
OPPOSITE = {"like": "dislike", "dislike": "like"}  # one or neither
SNAPSHOT = ("title", "start", "end", "all_day", "venue", "category_name", "url")


def name_key(name: str) -> str:
    """Venue and show names that differ only in capitals, accents, punctuation
    or spacing count as the same. Same rule as nameKey in site/js/state.js."""
    plain = unicodedata.normalize("NFKD", name).lower().replace("&", "and")
    return "".join(c for c in plain if c == "|" or unicodedata.category(c)[0] in "LN") or name.strip().lower()


class LocalFlags:
    """One JSON file, shared by the website and the sync. Each change holds a
    lock from read to write, and the file is swapped in whole, so neither can
    undo or damage the other's work. Each day's first change keeps a copy of
    the file as it was, for the last KEEP days."""
    KEEP = 14

    def __init__(self, path: Path = LOCAL):
        self.path = path
        self.backups = path.parent / "backups"

    @contextmanager
    def _locked(self):
        self.path.parent.mkdir(exist_ok=True)
        with open(self.path.with_suffix(".lock"), "w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)  # released when the file closes
            yield

    def _all(self) -> dict:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text())
        except ValueError:
            return self._newest_backup()

    def _daily(self) -> list[Path]:
        return sorted(self.backups.glob(f"{self.path.stem}-[0-9]*.json"))

    def _newest_backup(self) -> dict:
        for copy in reversed(self._daily()):
            try:
                data = json.loads(copy.read_text())
            except ValueError:
                continue
            print(f"warning: {self.path.name} is damaged; using {copy.name}")
            return data
        raise ValueError(f"{self.path} is damaged and there is no backup")

    def _write(self, data: dict) -> None:
        if self.path.exists():
            today = self.backups / f"{self.path.stem}-{date.today()}.json"
            if not today.exists():
                try:
                    json.loads(self.path.read_text())
                except ValueError:  # never back up a damaged file; set it aside
                    shutil.copy2(self.path, self.path.with_suffix(".damaged"))
                else:
                    self.backups.mkdir(exist_ok=True)
                    shutil.copy2(self.path, today)
                    for old in self._daily()[:-self.KEEP]:
                        old.unlink()
        new = self.path.with_suffix(".tmp")
        with open(new, "w") as handle:
            handle.write(json.dumps(data, indent=1))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(new, self.path)

    def for_user(self, user: str) -> dict[str, dict]:
        return self._all().get(user, {})

    def one(self, user: str, event_id: str) -> dict | None:
        return self.for_user(user).get(event_id)

    def everyone(self) -> dict[str, dict[str, dict]]:
        return self._all()

    def change(self, user: str, event_id: str, edit) -> dict | None:
        """Save edit(current item or None); returning None removes it."""
        with self._locked():
            data = self._all()
            mine = data.setdefault(user, {})
            flag = edit(mine.get(event_id))
            if flag:
                mine[event_id] = flag
            else:
                mine.pop(event_id, None)
            self._write(data)
            return flag

    def put(self, user: str, event_id: str, flag: dict | None) -> None:
        self.change(user, event_id, lambda _: flag)

    def shelf(self) -> LocalShelf:
        return LocalShelf(self.path.with_name(f"{self.path.stem}-list.json"))


class LocalShelf(LocalFlags):
    """Where public_events.py keeps its lists on this computer: a file of its own, which can
    be made again at any time, so it needs no backups."""

    def _all(self) -> dict:
        try:
            return json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}

    def _write(self, data: dict) -> None:
        new = self.path.with_suffix(".tmp")
        new.write_text(json.dumps(data))
        os.replace(new, self.path)


class DynamoFlags:
    def __init__(self, table_name: str, table=None):
        if table is None:
            import boto3

            table = boto3.resource("dynamodb").Table(table_name)
        self.table = table

    def for_user(self, user: str) -> dict[str, dict]:
        from boto3.dynamodb.conditions import Key

        items, query = [], {"KeyConditionExpression": Key("user").eq(user), "ConsistentRead": True}
        while True:
            page = self.table.query(**query)
            items += page["Items"]
            if "LastEvaluatedKey" not in page:
                break
            query["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        return {i["event_id"]: {k: v for k, v in i.items() if k not in KEYS} for i in items}

    def one(self, user: str, event_id: str) -> dict | None:
        from boto3.dynamodb.conditions import Key

        found = self.table.query(KeyConditionExpression=Key("user").eq(user) & Key("event_id").eq(event_id), ConsistentRead=True)["Items"]
        return {k: v for k, v in found[0].items() if k not in KEYS} if found else None

    def everyone(self) -> dict[str, dict[str, dict]]:
        """Every user's flags. The table is small: a few people, a few hundred marks."""
        found, scan = {}, {}
        while True:
            page = self.table.scan(**scan)
            for i in page["Items"]:
                if "data" in i and "pieces" in i:  # public_events.py's lists
                    continue
                found.setdefault(i["user"], {})[i["event_id"]] = {
                    k: v for k, v in i.items() if k not in KEYS}
            if "LastEvaluatedKey" not in page:
                return found
            scan["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def shelf(self) -> DynamoFlags:
        return self  # public_events.py's lists are in the same table, under names of their own

    def put(self, user: str, event_id: str, flag: dict | None) -> None:
        if flag:
            item = {"user": user, "event_id": event_id, **flag}
            self.table.put_item(Item={k: v for k, v in item.items() if v is not None})
        else:
            self.table.delete_item(Key={"user": user, "event_id": event_id})


    def change(self, user: str, event_id: str, edit) -> dict | None:
        """Save edit(current item or None); returning None removes it. If someone
        else changed the item in between, start again from their version."""
        from boto3.dynamodb.conditions import Attr, Key

        for _ in range(8):
            found = self.table.query(KeyConditionExpression=Key("user").eq(user) & Key("event_id").eq(event_id),
                                     ConsistentRead=True)["Items"]
            rev = found[0].get("rev") if found else None
            current = {k: v for k, v in found[0].items() if k not in KEYS} if found else None
            flag = edit(current)
            unchanged = Attr("rev").not_exists() if rev is None else Attr("rev").eq(rev)
            try:
                if flag:
                    item = {"user": user, "event_id": event_id, **flag, "rev": int(rev or 0) + 1}
                    self.table.put_item(Item={k: v for k, v in item.items() if v is not None}, ConditionExpression=unchanged)
                elif found:
                    self.table.delete_item(Key={"user": user, "event_id": event_id}, ConditionExpression=unchanged)
                return flag
            except self.table.meta.client.exceptions.ConditionalCheckFailedException:
                continue
        raise RuntimeError("couldn't save: too many changes at once")


def get_flags():
    table = os.environ.get("FLAGS_TABLE")
    return DynamoFlags(table) if table else LocalFlags()


def updated(current: dict | None, change: dict, event: dict | None) -> dict | None:
    """Apply a change like {"star": true} to a flag; None means nothing left to keep."""
    flag = {**(current or {})}
    for field in FIELDS:
        if field in change:
            flag[field] = bool(change[field])
            if flag[field] and field in OPPOSITE:
                flag[OPPOSITE[field]] = False
    if "note" in change:
        flag["note"] = str(change["note"])[:500]
    if flag.get("going") and event:
        flag["event"] = {k: event.get(k) for k in SNAPSHOT}
    if not flag.get("going"):
        flag.pop("event", None)
    if not any(flag.get(field) for field in ("star", "going", "like", "dislike")):
        flag.pop("about", None)
    elif event:
        flag["about"] = {k: event.get(k) or "" for k in ("title", "venue", "category")}
    flag = {k: v for k, v in flag.items() if v}
    return flag or None
