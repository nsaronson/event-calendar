"""Emails about changed plans."""
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from social_calendar.model import Event, SourceResult, TZ
from social_calendar.storage.events import LocalStore, save
from social_calendar.storage.flags import LocalFlags
from social_calendar.website import change_email

CONFIG = {"categories": {"comedy": {"name": "Comedy"}, "trivia": {"name": "Trivia"}}, "sources": {}}


class ChangeEmailTest(unittest.TestCase):
    def test_changes_reach_people_with_stars(self):
        with tempfile.TemporaryDirectory() as folder:
            store, flags = LocalStore(Path(folder) / "e.json"), LocalFlags(Path(folder) / "f.json")
            now = datetime.now(timezone.utc)
            start = (now + timedelta(days=3)).astimezone(TZ).replace(hour=19, minute=0, second=0, microsecond=0)
            show = Event("club", "1", "Show", start, "Club", "https://e.com", category="comedy")
            save(store, CONFIG, [SourceResult("club", [show])], now)
            flags.put("me@x.com", show.key, {"going": True})
            flags.put("quiet@x.com", show.key, {"star": True})
            flags.put("quiet@x.com", "profile", {"emails": False})
            moved = Event("club", "1", "Show", start + timedelta(hours=2), "Club", "https://e.com", category="comedy")
            changes = []
            save(store, CONFIG, [SourceResult("club", [moved])], now, changes=changes)
            self.assertEqual([c["kind"] for c in changes], ["changed"])
            sent = []
            ses = type("SES", (), {"send_email": lambda self, **k: sent.append(k)})()
            with patch.dict(os.environ, {"NOTIFY_FROM": "alerts@x.com"}):
                self.assertEqual(change_email.send_all(changes, flags, ses=ses), 1)
            self.assertEqual(sent[0]["Destination"]["ToAddresses"], ["me@x.com"])
            body = sent[0]["Message"]["Body"]["Text"]["Data"]
            self.assertIn("[Going] Show", body)
            self.assertIn("7:00 PM -> ", body)
