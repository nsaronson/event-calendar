"""The copy of the page that gets published (scripts/build_site.py)."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts import build_site
from tests.site import SCRIPTS, STYLES, SITE


class BuildTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.site = Path(folder.name) / "site"
        self.version = build_site.build(self.site)

    def test_every_link_is_there_and_carries_the_version(self):
        for name, wanted in (("index.html", {"site.css", "site.js"}), ("privacy.html", {"site.css"})):
            links = re.findall(r'<(?:script|link rel="stylesheet")[^>]* (?:src|href)="([^"]+)"', (self.site / name).read_text())
            self.assertEqual(sorted(links), sorted(f"{file}?v={self.version}" for file in wanted), name)
            for file in wanted:
                self.assertTrue((self.site / file).is_file())
        (map_link,) = re.findall(r'\.src = "(js/[^"]+)"', (self.site / "site.js").read_text())
        self.assertEqual(map_link, f"js/map.js?v={self.version}")
        self.assertTrue((self.site / "js/map.js").is_file())

    def test_joined_in_the_order_of_the_page(self):
        for joined, names in (("site.css", STYLES), ("site.js", SCRIPTS)):
            whole = "".join((SITE / name).read_text() for name in names)
            self.assertEqual((self.site / joined).read_text().replace(f"map.js?v={self.version}", "map.js"), whole)

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_joined_code_parses(self):
        result = subprocess.run(["node", "--check", self.site / "site.js"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
