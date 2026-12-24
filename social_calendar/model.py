from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/New_York")


@dataclass
class Event:
    source: str
    uid: str  # stable within a source
    title: str
    start: datetime | date  # a plain date means the time isn't known
    venue: str
    url: str
    end: datetime | date | None = None  # a date: last day of a multi-day run
    details: str = ""  # shown in the calendar
    text: str = ""  # extra text used only for picking a category
    about: str = ""  # what it is: the site's own description, cut short by about.settle()
    category: str = ""
    favorite: bool = False
    geo: tuple[float, float] | None = None  # (lat, lon)
    city: str = ""  # from geo: "Somerville", "Brookline"
    neighborhood: str = ""  # from geo, in Boston/Cambridge/Somerville: "Union Square"
    price: float | None = None  # lowest known ticket price in dollars; None = not known
    deal: str = ""  # set by prices.py: "Free", "Pay what you can", "$10", "No cover"...

    @property
    def timed(self) -> bool:
        return isinstance(self.start, datetime)

    @property
    def day(self) -> date:
        return self.start.astimezone(TZ).date() if self.timed else self.start

    @property
    def key(self) -> str:
        # Stable across runs, so the same show always maps to the same saved item.
        return hashlib.sha256(f"{self.source}|{self.uid}".encode()).hexdigest()[:40]

    @property
    def last_day(self) -> date:
        return self.end if isinstance(self.end, date) and not self.timed else self.day

    def upcoming(self, now: datetime) -> bool:
        """Not started yet; for a multi-day run, not over yet."""
        return self.start > now if self.timed else self.last_day >= now.astimezone(TZ).date()

    def default_end(self) -> datetime | date:
        if not self.timed:
            return (self.end if self.end else self.start) + timedelta(days=1)
        return self.end or self.start + timedelta(hours=3 if self.category == "sports" else 2)


@dataclass
class SourceResult:
    name: str
    events: list[Event] = field(default_factory=list)
    error: str = ""
    skipped: str = ""
    seconds: float = 0.0  # how long collecting took

    @property
    def ok(self) -> bool:
        return not self.error and not self.skipped
