from contextlib import contextmanager
from unittest.mock import patch

from social_calendar.sources import helpers


@contextmanager
def patch_fetch(module, *args, **kwargs):
    """Stands in for fetch() both in one file of social_calendar/sources and in the
    fetch_all() it shares with the others."""
    with patch.object(module, "fetch", *args, **kwargs) as fake, patch.object(helpers, "fetch", fake):
        yield fake
