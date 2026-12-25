"""Polite fetching: robots.txt, and reading each page once."""
import unittest
from unittest.mock import patch

from social_calendar.collecting import fetching


class RobotsTest(unittest.TestCase):
    TEXT = """
User-agent: Googlebot
Disallow: /

User-agent: *
Disallow: /showtimes?
Disallow: /collections/*sort_by*
Disallow: /private/
Allow: /private/ok$
Disallow:
"""

    def allowed(self, path):
        return fetching.path_allowed(fetching.parse_robots(self.TEXT), path)

    def test_rules(self):
        self.assertTrue(self.allowed("/showtimes"))
        self.assertFalse(self.allowed("/showtimes?date=2027-01-01"))
        self.assertFalse(self.allowed("/collections/events?sort_by=price"))
        self.assertTrue(self.allowed("/collections/events"))
        self.assertFalse(self.allowed("/private/x"))
        self.assertTrue(self.allowed("/private/ok"))  # longer Allow wins
        self.assertFalse(self.allowed("/private/ok/more"))  # $ anchors the end

    def test_crawl_delay(self):
        self.assertEqual(fetching.crawl_delay("User-agent: *\nCrawl-delay: 3\n"), 3)
        self.assertEqual(fetching.crawl_delay("User-agent: *\nCrawl-delay: 3\nUser-agent: social-calendar\nCrawl-delay: 1\n"), 1)
        self.assertEqual(fetching.crawl_delay("User-agent: *\nCrawl-delay: 600\n"), fetching.MAX_CRAWL_DELAY)
        self.assertEqual(fetching.crawl_delay("User-agent: *\nDisallow: /x\n"), 0)

    def test_named_group_beats_star(self):
        rules = fetching.parse_robots("User-agent: *\nDisallow: /\n\nUser-agent: social-calendar\nAllow: /\n")
        self.assertTrue(fetching.path_allowed(rules, "/anything"))

    def test_none_published(self):
        self.assertTrue(fetching.path_allowed(None, "/x"))
        self.assertTrue(fetching.path_allowed(fetching.parse_robots("# nothing\n"), "/x"))

    def test_fetch_refuses_disallowed(self):
        fetching.reset()
        with patch.object(fetching, "_get", return_value="User-agent: *\nDisallow: /no\n") as get:
            self.assertRaises(fetching.Disallowed, fetching.fetch, "https://example.com/no/page")
            self.assertEqual(get.call_count, 1)  # only robots.txt was read
        fetching.reset()

    def test_cached_within_a_run(self):
        fetching.reset()
        with patch.object(fetching, "_get", side_effect=["", "page"]) as get:
            self.assertEqual(fetching.fetch("https://example.com/a"), "page")
            self.assertEqual(fetching.fetch("https://example.com/a"), "page")
            self.assertEqual(get.call_count, 2)  # robots.txt + the page once
        fetching.reset()

    def test_only_the_api_address_skips_robots(self):
        with patch.object(fetching, "robots_rules", return_value=[(False, "/")]):
            self.assertTrue(fetching.allowed("https://serpapi.com/search.json?q=x"))
            self.assertFalse(fetching.allowed("https://serpapi.com/searches/x"))
            self.assertFalse(fetching.allowed("https://example.com/search.json"))
