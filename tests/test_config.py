"""A half-saved config.toml."""
import unittest
from unittest.mock import patch


class SiteConfigTest(unittest.TestCase):
    """Changing config.toml must never blank a running site."""

    def test_unknown_types_and_half_saved_files(self):
        import tempfile
        from pathlib import Path
        from social_calendar import api
        from social_calendar.collecting import collect
        good = '[categories.music]\nname = "Music"\n[sources.a]\ntype = "jsonld"\ncategory = "music"\n'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.toml"
            read = lambda strict: collect.load_config(path, strict=strict)
            with patch.object(api, "read_config", side_effect=read), patch.dict(api._last_good, clear=True):
                path.write_text(good + '[sources.b]\ntype = "brand_new"\ncategory = "music"\n')
                self.assertEqual(list(api.load_config()["sources"]), ["a"])
                with self.assertRaises(ValueError):
                    collect.load_config(path)  # the sync still refuses
                path.write_text(good + "[sources.b")
                self.assertEqual(list(api.load_config()["sources"]), ["a"])
