"""Favorites, hides and stars must survive the sync, other tabs and crashes."""
import json
import multiprocessing
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from social_calendar.storage.flags import DynamoFlags, LocalFlags, name_key, updated


def add_many(path, user, count):
    flags = LocalFlags(Path(path))
    for i in range(count):
        flags.change(user, "profile", lambda now: {"names": [*(now or {}).get("names", []), i]})


class LocalFlagsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "flags.json"
        self.flags = LocalFlags(self.path)

    def test_programs_saving_at_once_lose_nothing(self):
        run = multiprocessing.get_context("spawn").Process
        jobs = [run(target=add_many, args=(str(self.path), user, 40)) for user in ("me", "me", "_site")]
        for job in jobs:
            job.start()
        for job in jobs:
            job.join()
        self.assertEqual(len(self.flags.for_user("me")["profile"]["names"]), 80)
        self.assertEqual(len(self.flags.for_user("_site")["profile"]["names"]), 40)

    def test_damaged_file_falls_back_to_the_backup(self):
        self.flags.put("me", "a", {"star": True})
        self.flags.put("me", "b", {"star": True})  # the first change to an existing file makes the backup
        self.path.write_text(self.path.read_text()[:20])
        with patch("builtins.print"):
            self.assertEqual(self.flags.for_user("me"), {"a": {"star": True}})
            self.flags.put("me", "c", {"star": True})
        self.assertEqual(sorted(json.loads(self.path.read_text())["me"]), ["a", "c"])

    def test_damaged_file_without_a_backup_is_never_overwritten(self):
        self.path.write_text("{oops")
        with self.assertRaises(ValueError):
            self.flags.put("me", "a", {"star": True})
        self.assertEqual(self.path.read_text(), "{oops")

    def test_old_backups_are_dropped(self):
        self.flags.put("me", "a", {"star": True})
        self.flags.backups.mkdir()
        for day in range(1, 21):
            (self.flags.backups / f"flags-2026-01-{day:02}.json").write_text("{}")
        keep = self.flags.backups / "flags-before-something.json"
        keep.write_text("{}")
        self.flags.put("me", "b", {"star": True})
        self.assertEqual(len(self.flags._daily()), LocalFlags.KEEP)
        self.assertTrue(keep.exists())  # only the daily ones are cleaned up

    def test_name_key(self):
        self.assertEqual(name_key("Trivia Night!|Club Café"), name_key("trivia  night|club cafe"))
        self.assertEqual(name_key("Harry's Bar & Grill"), name_key("Harry\u2019s Bar and Grill"))
        self.assertNotEqual(name_key("Trivia|A"), name_key("TriviaA"))
        self.assertEqual(name_key("!!!"), "!!!")


class Conflict(Exception):
    pass


class FakeTable:
    """Just enough of a DynamoDB table; `interrupt` runs once, between read and write."""
    def __init__(self, interrupt=None):
        self.item, self.interrupt = None, interrupt
        self.meta = types.SimpleNamespace(client=types.SimpleNamespace(
            exceptions=types.SimpleNamespace(ConditionalCheckFailedException=Conflict)))

    def query(self, **_):
        found = {"Items": [dict(self.item)] if self.item else []}
        if self.interrupt:
            run, self.interrupt = self.interrupt, None
            run(self)
        return found

    def _check(self, condition):
        if (self.item or {}).get("rev") != condition:
            raise Conflict

    def put_item(self, Item, ConditionExpression):
        self._check(ConditionExpression)
        self.item = Item

    def delete_item(self, Key, ConditionExpression):
        self._check(ConditionExpression)
        self.item = None


class DynamoChangeTest(unittest.TestCase):
    def test_a_change_made_in_between_is_kept(self):
        class Attr:  # conditions become the revision they expect
            def __init__(self, name): pass
            def not_exists(self): return None
            def eq(self, value): return value

        class Key(Attr):
            def eq(self, value): return True

        fake = types.ModuleType("boto3.dynamodb.conditions")
        fake.Attr, fake.Key = Attr, Key
        modules = {"boto3": types.ModuleType("boto3"), "boto3.dynamodb": types.ModuleType("boto3.dynamodb"),
                   "boto3.dynamodb.conditions": fake}

        def other_tab(table):
            table.item = {"user": "me", "event_id": "profile", "names": ["theirs"], "rev": 1}

        with patch.dict(sys.modules, modules):
            flags = DynamoFlags("x", table=FakeTable(other_tab))
            saved = flags.change("me", "profile", lambda now: {"names": [*(now or {}).get("names", []), "mine"]})
            self.assertEqual(saved, {"names": ["theirs", "mine"]})
            self.assertEqual(flags.table.item["rev"], 2)
            self.assertIsNone(flags.change("me", "profile", lambda now: None))
            self.assertIsNone(flags.table.item)


class ThumbsTest(unittest.TestCase):
    EVENT = {"title": "Raunch", "venue": "Improv Asylum, 216 Hanover St", "category": "comedy", "url": "x"}

    def test_like_or_dislike_never_both(self):
        flag = updated(None, {"like": True}, self.EVENT)
        self.assertEqual(flag, {"like": True, "about": {k: self.EVENT[k] for k in ("title", "venue", "category")}})
        flag = updated({**flag, "star": True}, {"dislike": True}, self.EVENT)
        self.assertEqual((flag.get("like"), flag["dislike"], flag["star"]), (None, True, True))  # saving is separate

    def test_what_its_about_outlives_the_event(self):
        flag = updated(updated(None, {"like": True, "star": True}, self.EVENT), {"star": False}, None)
        self.assertEqual(flag["about"]["title"], "Raunch")
        self.assertIsNone(updated(flag, {"like": False}, None))
        self.assertEqual(updated(None, {"hide": True}, self.EVENT), {"hide": True})  # hiding isn't disliking


if __name__ == "__main__":
    unittest.main()
