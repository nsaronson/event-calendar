from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

USER_AGENT = "Mozilla/5.0 (compatible; social-calendar/1.0; personal event calendar)"
RETRY = {429, 500, 502, 503, 504}


def fetch(url: str, *, method="GET", data: bytes | None = None, headers=None, attempts=4) -> str:
    """Fetch a URL, retrying temporary failures. Raises HTTPError otherwise."""
    request = urllib.request.Request(
        url, data=data, method=method, headers={"User-Agent": USER_AGENT, **(headers or {})}
    )
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as error:
            if error.code not in RETRY or attempt == attempts - 1:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == attempts - 1:
                raise
        time.sleep(2**attempt)
    raise AssertionError("unreachable")


def fetch_json(url: str, **kwargs):
    return json.loads(fetch(url, **kwargs))
