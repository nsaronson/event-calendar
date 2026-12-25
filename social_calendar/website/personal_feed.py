"""A calendar feed (iCalendar) of the events someone starred or is going to.

Calendar apps re-read the feed every few hours, so a changed time or a
cancellation shows up on its own. Times are written in UTC, which every
calendar app understands without needing time-zone definitions.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone


def esc(text: str) -> str:
    return (str(text or "").replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\r", "").replace("\n", "\\n"))


def fold(line: str) -> list[str]:
    """Lines over 75 bytes continue on the next line after a space (RFC 5545)."""
    out, data = [], line.encode()
    while len(data) > 75:
        cut = 75
        while (data[cut] & 0xC0) == 0x80:  # don't split a UTF-8 character
            cut -= 1
        out.append(data[:cut].decode())
        data = b" " + data[cut:]
    out.append(data.decode())
    return out


def stamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def feed(items: list[dict], name: str, now: datetime) -> str:
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Go Do Something//EN", "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH", f"X-WR-CALNAME:{esc(name)}", "REFRESH-INTERVAL;VALUE=DURATION:PT6H",
        "X-PUBLISHED-TTL:PT6H",
    ]
    for item in items:
        gone = item.get("status") == "gone"
        title = ("[No longer listed] " if gone else "") + item["title"]
        lines += ["BEGIN:VEVENT", f"UID:{item['id']}@going-out", f"DTSTAMP:{stamp(now)}",
                  f"SUMMARY:{esc(title)}", f"LOCATION:{esc(item.get('venue'))}",
                  f"DESCRIPTION:{esc(chr(10).join(x for x in (item.get('about'), item.get('details'), item.get('url')) if x))}"]
        if item.get("url"):
            lines.append(f"URL:{item['url']}")
        if item.get("all_day"):
            first = date.fromisoformat(item["start"][:10])
            last = date.fromisoformat((item.get("end") or item["start"])[:10])
            lines += [f"DTSTART;VALUE=DATE:{first:%Y%m%d}", f"DTEND;VALUE=DATE:{last + timedelta(days=1):%Y%m%d}"]
        else:
            start = datetime.fromisoformat(item["start"])
            end = datetime.fromisoformat(item["end"]) if item.get("end") else start + timedelta(hours=2)
            lines += [f"DTSTART:{stamp(start)}", f"DTEND:{stamp(end)}"]
        if gone:
            lines.append("STATUS:CANCELLED")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(part for line in lines for part in fold(line)) + "\r\n"
