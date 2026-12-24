"""Read events from a calendar feed (iCalendar / .ics).

Covers what venue calendars use: time zones, all-day events, cancelled dates,
and events repeating daily, weekly, monthly or yearly. A repeat rule with parts
not handled here keeps only its first date, rather than guessing.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta, timezone
from itertools import takewhile
from zoneinfo import ZoneInfo

from .http import fetch
from .model import TZ, Event
from .sources import SOURCE_TYPES, Window, clean

LINE = re.compile(r'^([A-Za-z0-9-]+)((?:;[^=;:]+=(?:"[^"]*"|[^;:]*))*):(.*)$')
DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
ZONES = {"Eastern Standard Time": "America/New_York", "Eastern Time": "America/New_York"}  # Outlook's names
HANDLED = {"FREQ", "INTERVAL", "COUNT", "UNTIL", "BYDAY", "BYMONTHDAY", "BYSETPOS", "WKST"}
MOST_DATES = 5000  # per repeating event, so an endless rule ends


def ical(name: str, settings: dict, window: Window) -> list[Event]:
    """settings: feed (the .ics address), url (the page to link to), venue."""
    return parse_ical(name, settings, fetch(settings["feed"]), window)


def is_calendar(text: str) -> bool:
    return text.lstrip("\ufeff \r\n\t")[:15].upper() == "BEGIN:VCALENDAR"


def read_components(text: str) -> tuple[str, list[dict]]:
    """(calendar name, [{"SUMMARY": (params, value), ..., "EXDATE": [...]}])."""
    title, found, item, inside = "", [], None, 0
    for line in re.sub(r"\r?\n[ \t]", "", text).splitlines():
        match = LINE.match(line)
        if not match:
            continue
        key, raw, value = match.group(1).upper(), match.group(2), match.group(3)
        if key == "BEGIN" and value.upper() == "VEVENT":
            item, inside = {"EXDATE": []}, 0
        elif item is None:
            if key == "X-WR-CALNAME":
                title = plain(value)
        elif key == "BEGIN":
            inside += 1  # an alarm inside the event
        elif key == "END" and value.upper() == "VEVENT":
            found.append(item)
            item = None
        elif key == "END":
            inside -= 1
        elif not inside:
            params = {k.upper(): v.strip('"') for k, v in re.findall(r';([^=;:]+)=("[^"]*"|[^;:]*)', raw)}
            if key == "EXDATE":
                item[key].append((params, value))
            else:
                item.setdefault(key, (params, value))
    return title, found


def plain(value: str) -> str:
    """Undo iCalendar escaping, and any markup."""
    value = re.sub(r"\\([nN,;\\])", lambda m: " " if m.group(1) in "nN" else m.group(1), value)
    return clean(value)


def zone(name: str | None):
    try:
        return ZoneInfo(ZONES.get(name, name)) if name else TZ
    except (KeyError, ValueError, OSError):
        return TZ


def moment(params: dict, value: str) -> datetime | date:
    value = value.strip()
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
        return datetime.strptime(value[:8], "%Y%m%d").date()
    if value.endswith("Z"):
        return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    return datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=zone(params.get("TZID")))


def local(when: datetime | date) -> datetime | date:
    return when.astimezone(TZ) if isinstance(when, datetime) else when


def in_month(rule: dict, year: int, month: int, first: date) -> list[date]:
    """The days a monthly (or yearly) rule picks in one month."""
    length = calendar.monthrange(year, month)[1]
    if rule.get("BYDAY"):
        days = []
        for part in rule["BYDAY"].split(","):
            number, name = re.fullmatch(r"([+-]?\d+)?(\w\w)", part).groups()
            matching = [date(year, month, d) for d in range(1, length + 1)
                        if date(year, month, d).weekday() == DAYS.index(name)]
            if number:
                n = int(number)
                matching = matching[n - 1:n] if n > 0 else matching[n:][:1]
            days += matching
        days.sort()
    else:
        wanted = [int(d) for d in rule.get("BYMONTHDAY", str(first.day)).split(",")]
        days = sorted(date(year, month, d if d > 0 else length + 1 + d) for d in wanted if 1 <= abs(d) <= length)
    if rule.get("BYSETPOS"):
        at = [int(n) for n in rule["BYSETPOS"].split(",")]
        days = sorted({days[n - 1 if n > 0 else n] for n in at if n and abs(n) <= len(days)})
    return days


def rule_days(rule: dict, first: date):
    """Days a repeat rule picks, from `first` on, without end."""
    step, freq = max(1, int(rule.get("INTERVAL", 1))), rule["FREQ"]
    if freq == "DAILY":
        wanted = {DAYS.index(d) for d in rule["BYDAY"].split(",")} if rule.get("BYDAY") else set(range(7))
        day = first
        while True:
            if day.weekday() in wanted:
                yield day
            day += timedelta(days=step)
    elif freq == "WEEKLY":
        begins = DAYS.index(rule.get("WKST", "MO"))
        week = first - timedelta(days=(first.weekday() - begins) % 7)
        wanted = sorted((DAYS.index(d) - begins) % 7 for d in rule.get("BYDAY", DAYS[first.weekday()]).split(","))
        while True:
            yield from (day for day in (week + timedelta(days=n) for n in wanted) if day >= first)
            week += timedelta(weeks=step)
    else:
        months = step * (12 if freq == "YEARLY" else 1)
        at = first.year * 12 + first.month - 1
        while True:
            yield from (day for day in in_month(rule, at // 12, at % 12 + 1, first) if day >= first)
            at += months


def repeats(item: dict, start: datetime | date, last: date) -> list[datetime | date]:
    """Every start of an event up to `last`, following its repeat rule."""
    if "RRULE" not in item:
        return [start]
    rule = dict(part.upper().split("=", 1) for part in item["RRULE"][1].split(";") if "=" in part)
    first = start.date() if isinstance(start, datetime) else start

    def on(day: date):
        return datetime.combine(day, start.timetz()) if isinstance(start, datetime) else day

    try:
        if (set(rule) - HANDLED or rule.get("FREQ") not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY")
                or (rule["FREQ"] == "YEARLY" and rule.get("BYDAY"))):
            return [start]
        until = moment({}, rule["UNTIL"]) if rule.get("UNTIL") else None
        if isinstance(until, datetime) and not rule["UNTIL"].endswith("Z") and isinstance(start, datetime):
            until = until.replace(tzinfo=start.tzinfo)
        count = int(rule.get("COUNT", MOST_DATES))

        def within(day: date) -> bool:
            if day > last:
                return False
            if isinstance(until, datetime) and isinstance(start, datetime):
                return on(day) <= until
            return not until or day <= (until.date() if isinstance(until, datetime) else until)

        found = []
        for day in takewhile(within, rule_days(rule, first)):
            found.append(on(day))
            if len(found) >= min(count, MOST_DATES):
                break
        # The first date counts even when the rule itself wouldn't pick it.
        return found if start in found or first > last else [start, *found][:count]
    except (ValueError, KeyError, AttributeError, OverflowError):
        return [start]


def parse_ical(name: str, settings: dict, text: str, window: Window) -> list[Event]:
    if not is_calendar(text):
        raise ValueError("the calendar feed didn't return a calendar; its address may have changed")
    _, items = read_components(text)
    cancelled = lambda i: i.get("STATUS", ({}, ""))[1].strip().upper() == "CANCELLED"  # noqa: E731
    uid = lambda i: i.get("UID", ({}, ""))[1]  # noqa: E731
    changed = set()  # single dates of a repeating event that were moved, edited or cancelled
    for item in items:
        if "RECURRENCE-ID" in item:
            try:
                changed.add((uid(item), local(moment(*item["RECURRENCE-ID"]))))
            except ValueError:
                continue
    events = []
    for item in items:
        title = plain(item.get("SUMMARY", ({}, ""))[1])
        if cancelled(item) or not title or "DTSTART" not in item:
            continue
        try:
            start = moment(*item["DTSTART"])
            end = moment(*item["DTEND"]) if "DTEND" in item else None
            skipped = {local(moment(p, v)) for p, values in item["EXDATE"] for v in values.split(",")}
        except ValueError:
            continue  # one broken event shouldn't hide the rest
        length = end - start if end is not None and isinstance(end, datetime) == isinstance(start, datetime) else None
        link = item.get("URL", ({}, ""))[1].strip()
        for at in repeats(item, start, window.last):
            when = local(at)
            if "RRULE" in item and (when in skipped or (uid(item), when) in changed):
                continue
            finish = None
            if length and isinstance(when, datetime):
                finish = when + length if timedelta(0) < length < timedelta(hours=12) else None
            elif length and length > timedelta(days=1):
                finish = when + length - timedelta(days=1)  # the feed's end is the day after the last
            mark = item.get("RECURRENCE-ID", ({}, ""))[1] or (when.isoformat() if "RRULE" in item else "")
            event = Event(
                source=name, uid=f"{uid(item) or title}|{mark}" if mark or uid(item) else f"{title}|{when.isoformat()}",
                title=title, start=when, end=finish, venue=settings["venue"],
                url=link if link.startswith(("https://", "http://")) else settings["url"],
                text=plain(item.get("DESCRIPTION", ({}, ""))[1]),
                about=plain(item.get("DESCRIPTION", ({}, ""))[1]),
            )
            if event.last_day >= window.first and event.day <= window.last:
                events.append(event)
    return events


def places(text: str) -> set[str]:
    """The different locations a feed's events give (first part of each)."""
    return {p for p in (plain(i.get("LOCATION", ({}, ""))[1]).split(",")[0].strip().lower()
                        for i in read_components(text)[1]) if p}


SOURCE_TYPES["ical"] = ical
