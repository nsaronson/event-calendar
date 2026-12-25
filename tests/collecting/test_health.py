"""A source that suddenly lists much less."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from social_calendar.collecting import health
from social_calendar.model import Event, SourceResult
from social_calendar.storage.flags import LocalFlags


class GuardTest(unittest.TestCase):
    def test_sudden_drop_held_then_accepted(self):
        with tempfile.TemporaryDirectory() as folder:
            flags = LocalFlags(Path(folder) / "f.json")
            config = {"sources": {"club": {}}}
            now = datetime.now(timezone.utc)
            shows = [Event("club", str(i), "S", now + timedelta(days=1), "v", "u") for i in range(40)]
            for _ in range(3):
                health.record([SourceResult("club", list(shows))], flags, now, {})
            for day in range(3):
                result = SourceResult("club", shows[:5])
                held = health.guard([result], flags, config)
                health.record([result], flags, now, held)
                if day < 2:
                    self.assertIn("usually about 40", result.error)
                    self.assertEqual(result.events, [])
                else:  # third low day in a row: believed
                    self.assertTrue(result.ok)
            row = health.overview(flags, config)[0]
            self.assertEqual((row["status"], row["count"]), ("ok", 5))
