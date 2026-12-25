"""What ./run.sh prints."""
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from social_calendar import main
from social_calendar.model import Event, SourceResult


class PreviewTest(unittest.TestCase):
    def test_preview_shows_local_times(self):
        show = Event("e", "1", "Talk", datetime(2027, 1, 20, 23, tzinfo=timezone.utc), "Hall", "u")
        with (patch.object(main, "full_config", return_value={"sources": {}}), patch.object(main, "load_keys"),
              patch.object(main, "collect", return_value=[SourceResult("e", [show])]), patch("builtins.print") as out):
            main.preview([])
        self.assertIn("6:00pm", out.call_args_list[0].args[0])


class LiveRemindersTest(unittest.TestCase):
    def test_lists_without_saying_who_added_them(self):
        self.lines = []
        flags = type("F", (), {"for_user": lambda s, u: {"reminder:1": {"name": "Club", "note": "Later", "added_by": "me@example.com", "added_at": "2026-12-20"},
                                                       "health:x": {"error": ""}}})()
        with patch.object(main, "live_flags", lambda: flags), patch("builtins.print", lambda *a: self.lines.append(" ".join(a))):
            main.reminders(live=True)
        text = "\n".join(self.lines)
        self.assertIn("Club", text)
        self.assertNotIn("me@example.com", text)
