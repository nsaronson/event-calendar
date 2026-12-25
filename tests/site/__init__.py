"""The page's files, as index.html loads them."""
import re
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent.parent / "site"
PAGE = (SITE / "index.html").read_text()
SCRIPTS = re.findall(r'<script src="([^":]+)"', PAGE)
STYLES = re.findall(r'<link rel="stylesheet" href="([^":]+)"', PAGE)
ALL_SCRIPTS = [*SCRIPTS, "js/map.js"]  # the map's comes when it's first opened


def read(names) -> str:
    return "\n".join((SITE / name).read_text() for name in names)
