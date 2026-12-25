"""Make the copy of site/ that gets published, and print its version.

    python3 scripts/build_site.py build/site

On this computer the page loads each file in site/js and site/css by itself. Visitors
get them joined into one of each, in the same order, which loads faster on a phone and
means the page's code arrives whole or not at all. Links to them carry the version, so
browsers fetch new copies instead of using ones they kept.
"""
import hashlib
import re
import shutil
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "site"
STYLE = re.compile(r'<link rel="stylesheet" href="(css/[\w-]+\.css)">\n')
SCRIPT = re.compile(r'<script src="(js/[\w-]+\.js)"></script>\n')
MAP = '"js/map.js"'  # loaded by the code when Map is first opened


def join(page: str, link: re.Pattern, new: str, folder: Path, name: str) -> str:
    """Put a page's files of one kind into one, and link to that where the first was."""
    files = link.findall(page)
    text = "".join((SITE / f).read_text() for f in files)
    if name.endswith(".js"):
        assert text.count(MAP) == 1, f"{MAP} should be in the code once"
        text = text.replace(MAP, f'{MAP[:-1]}?v={version()}"')
    (folder / name).write_text(text)
    start = link.search(page).start()
    return page[:start] + new + "\n" + link.sub("", page[start:])


def version() -> str:
    files = sorted([*SITE.glob("js/*.js"), *SITE.glob("css/*.css")])
    return hashlib.sha1(b"".join(f.read_bytes() for f in files)).hexdigest()[:10]


def build(folder: Path) -> str:
    shutil.copytree(SITE, folder, ignore=shutil.ignore_patterns("_*"))
    v = version()
    for path in folder.glob("*.html"):
        page = path.read_text()
        page = join(page, STYLE, f'<link rel="stylesheet" href="site.css?v={v}">', folder, "site.css")
        if SCRIPT.search(page):
            page = join(page, SCRIPT, f'<script src="site.js?v={v}"></script>', folder, "site.js")
        path.write_text(page)
    return v


if __name__ == "__main__":
    print(build(Path(sys.argv[1])))
