"""The page's code, checked without a browser."""
import re
import unittest
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "site"
BUILT_IN = set("""if for while switch catch function return typeof await async super import of in new
    Array Boolean Date Error Event Map Math Number Object Promise Set String WeakMap URL URLSearchParams Blob ResizeObserver
    constructor delete confirm prompt fetch parseInt encodeURIComponent decodeURIComponent getSelection matchMedia MutationObserver requestAnimationFrame setTimeout clearTimeout""".split())


class SiteTest(unittest.TestCase):
    def test_every_function_called_exists(self):
        # Starring once broke because setFlag was deleted while still in use.
        code = "\n".join((SITE / name).read_text() for name in ("app.js", "map.js", "search.js"))
        code = re.sub(r"(?<!:)//[^\n]*|/\*.*?\*/", "", code, flags=re.S)
        code = re.sub(r'"(?:\\.|[^"\\\n])*"', '""', code)
        defined = set(re.findall(r"(?:function|class|const|let|var)\s+([\w$]+)", code))
        defined |= set(re.findall(r"([\w$]+)\s*(?:,|\)|=|\}|:)", code))  # arguments and unpacked names
        called = set(re.findall(r"(?<![\w$.])([A-Za-z_$][\w$]*)\(", code))
        self.assertEqual(called - defined - BUILT_IN, set())

    def test_every_id_used_is_on_the_page(self):
        page = (SITE / "index.html").read_text()
        ids = set(re.findall(r'id="([\w-]+)"', page))
        for name in ("app.js", "map.js", "search.js"):
            used = set(re.findall(r'\$\("([\w-]+)"\)', (SITE / name).read_text()))
            made = set(re.findall(r'\.id = "([\w-]+)"', (SITE / name).read_text()))
            self.assertEqual(used - ids - made, set(), name)


if __name__ == "__main__":
    unittest.main()
