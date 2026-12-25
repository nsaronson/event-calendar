"""One-time events, and filling them in from a pasted post.

read_post() turns a caption (or the text of a flyer) into draft events with
plain rules. It never fetches anything and saves nothing: every draft is shown
in a form to be checked first.

Events are kept in the flags table under the shared "_site" user, as
"once:<id>", and collected as one source, "one-time". "spot:<handle>" remembers
which venue an account's posts are about, once an event from it is saved.
"""
from __future__ import annotations

import re
import secrets
import unicodedata
from datetime import date, datetime, timedelta

from ..model import TZ, Event
from ..sources.helpers import WEEKDAYS, at, calm_title, clean

SITE = "_site"
SOURCE = "one-time"
KEEP_PAST = 30  # days a finished event stays in the list behind the source

MONTHS = "january february march april may june july august september october november december".split()
MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
WEEKDAY = r"(?:mon(?:day)?|tue(?:s|sday)?|wed(?:s|nesday)?|thu(?:rs?|rsday)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)\.?"
YEAR = r"(?:,?\s*(?P<{}>20\d\d)\b)?"
DATED = re.compile(
    rf"(?:\b(?P<wd>{WEEKDAY})\b,?\s*(?:the\s+)?)?(?:"
    rf"\b(?P<m1>{MONTH})\s*(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?\b(?!:)(?!\s*[ap]\.?m)(?P<to>\s*(?:-|to|&|and)\s*\d{{1,2}}(?:st|nd|rd|th)?\b(?![:\d])(?!\s*[ap]\.?m))?{YEAR.format('y1')}"
    rf"|\b(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<m2>{MONTH})\b{YEAR.format('y2')}"
    rf"|(?<![\d/$.])(?P<m3>1[0-2]|0?[1-9])/(?P<d3>3[01]|[12]\d|0?[1-9])(?:/(?P<y3>(?:20)?\d\d))?(?![\d/])(?!\s*(?:off|price|lb|oz)\b))", re.I)
EVERY = re.compile(rf"\b(?:every|each)\s+(?P<a>{WEEKDAY})\b|\b(?P<b>mon|tues|wednes|thurs|fri|satur|sun)days\b|\bweekly\b[^\n.]*?\b(?P<c>{WEEKDAY})\b", re.I)
NEAR = re.compile(rf"\b(?P<rel>tonight|tonite|today|tomorrow(?:\s+night)?)\b|\b(?:(?P<next>next)\s+|this\s+)?(?P<wd>mon|tues|wednes|thurs|fri|satur|sun)day\b", re.I)
CLOCK = r"(?:\d{1,2}(?::[0-5]\d)?\s*(?:[ap]\.?\s?m\b\.?|[ap]\b)|noon|midnight)"
TIMES = re.compile(
    rf"(?P<a>\d{{1,2}}(?::[0-5]\d)?)\s*(?P<ap>[ap])?\.?\s?(?:m\b\.?)?\s*(?:-|to|til|till|until)\s*(?P<b>{CLOCK})"
    rf"|(?P<one>{CLOCK})", re.I)
BARE = re.compile(r"(?:@|\bat|\bdoors?:?|\bshow:?|\bmusic:?|\bstarts?(?:\s+at)?)\s*(?P<t>(?:1[0-2]|[1-9])(?::[0-5]\d)?)(?![\d:/%]|\s*(?:[ap]\.?m|\$|\+|[A-Z][a-z]+ (?:St|Ave|Sq)))\b", re.I)
NOT_EVENTS = re.compile(r"\b(?:on sale|pre-?sale|rsvp by|deadline|sign ?up by|apply by|submissions?|last call for|sales? ends?|posted)\b", re.I)
FILLER = re.compile(r"^(?:(?:please\s+)?(?:come\s+)?(?:join|see|catch)\s+(?:us|you|me)(?:\s+(?:at|for|on|this))*|come\s+(?:out|on down|by|through)(?:\s+(?:to|for))?|don.t miss|mark your calendars?(?:\s+for)?|save the date(?:\s+for)?|we.re (?:hosting|having)|happening|presents?|on|at|for|from|this|and|an?|&)\b[\s:,!.-]*", re.I)
EDGES = " \t\n-:|,;.~*•·@&/\\()[]<>=+_\"'"


def plain(text: str) -> str:
    """Styled letters, odd dashes and spaces as ordinary ones; emoji out."""
    text = unicodedata.normalize("NFKC", str(text)).replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"[–—−‒]", "-", text.replace("\r", "\n"))
    text = re.sub("📍", "\n@@place ", text)
    kept = []
    for c in text:
        kind = unicodedata.category(c)
        kept.append(c if c == "\n" or c == "|" else " " if kind in ("So", "Cs", "Co", "Cn", "Sk", "Zs", "Cc") or c in "•·" else "" if kind in ("Cf", "Mn", "Me") else c)
    return "\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in "".join(kept).split("\n"))


def month_of(word: str) -> int:
    return next(i for i, m in enumerate(MONTHS, 1) if m.startswith(word.lower().rstrip(".")[:3]))


def weekday_of(word: str) -> int:
    return next(i for i, d in enumerate(WEEKDAYS) if d.startswith(word.lower()[:3]))


def nearest(month: int, day: int, today: date) -> date | None:
    """The year that puts this closest, preferring the coming months."""
    found = []
    for year in (today.year - 1, today.year, today.year + 1):
        try:
            found.append(date(year, month, day))
        except ValueError:
            continue
    ahead = [d for d in found if -60 <= (d - today).days <= 304]
    return ahead[0] if ahead else None


def dates_in(line: str, today: date) -> list[tuple[int, int, date, str]]:
    """(from, to, day, what to double-check) for each full date in a line."""
    found = []
    for m in DATED.finditer(line):
        month = int(m["m3"]) if m["m3"] else month_of(m["m1"] or m["m2"])
        day = int(m["d1"] or m["d2"] or m["d3"])
        year = m["y1"] or m["y2"] or m["y3"]
        try:
            when = date(int(year) + (2000 if len(year) == 2 else 0), month, day) if year else nearest(month, day, today)
        except ValueError:
            continue
        if when is None:
            continue
        check = ""
        if m["wd"] and weekday_of(m["wd"]) != when.weekday():
            check = f"The post says {WEEKDAYS[weekday_of(m['wd'])].title()}, but {when:%B} {when.day} is a {when:%A}."
        elif m["to"]:
            check = "The post gives more than one date; this is the first."
        found.append((m.start(), m.end(), when, check))
    return found


def near_dates(line: str, today: date) -> list[tuple[int, int, date, str]]:
    """Tonight, tomorrow, this Friday."""
    found = []
    for m in NEAR.finditer(line):
        if m["rel"]:
            ahead = 1 if m["rel"].lower().startswith("tomorrow") else 0
        else:
            ahead = (weekday_of(m["wd"]) - today.weekday()) % 7
            if m["next"]:
                ahead += 7 if ahead < 7 - today.weekday() else 0
        when = today + timedelta(days=ahead)
        said = m[0].strip()
        found.append((m.start(), m.end(), when, f"The post says “{said}”, counted from {today:%B} {today.day}; check that's right."))
    return found


def clock(text: str, evening: bool = False) -> str:
    text = text.lower().replace(" ", "")
    if text in ("noon", "midnight"):
        return "12:00" if text == "noon" else "00:00"
    m = re.match(r"(\d{1,2})(?::(\d\d))?([ap])?", text)
    hour, minute = int(m[1]), int(m[2] or 0)
    if hour > 12 or hour == 0:
        return f"{hour:02}:{minute:02}" if hour < 24 and not m[3] else ""
    half = m[3] or ("p" if evening else "")
    if half:
        hour = hour % 12 + (12 if half == "p" else 0)
    return f"{hour:02}:{minute:02}"


def times_in(text: str) -> tuple[str, str, str]:
    """(start, end, what to double-check). A show time beats a doors time."""
    found = []
    for m in TIMES.finditer(text):
        before = text[max(0, m.start() - 16):m.start()].lower()
        if m["one"]:
            if re.search(r"(?:until|till?|by|before|ends?(?: at)?|close[sd]?(?: at)?)\s*$", before):
                continue
            start, end = clock(m["one"]), ""
        else:
            end, first = clock(m["b"]), m["a"]
            start = clock(first + (m["ap"] or ""))
            if not m["ap"] and end:  # 7-10pm, 11-2pm
                hour = int(first.split(":")[0])
                noon = end[:2] == "12" or m["b"].lower() == "midnight"
                late = "p" if noon or (int(end[:2]) >= 12 and hour % 12 < int(end[:2]) - 12) else "a" if int(end[:2]) >= 12 else (
                    "p" if hour % 12 >= int(end[:2]) else "a")
                if end[:2] == "12":
                    late = "a"
                start = clock(first + late)
        if start:
            found.append((start, end, "door" in before or re.match(r"\s*doors?\b", text[m.end():], re.I) is not None))
    if not found:
        for m in BARE.finditer(text):
            found.append((clock(m["t"], evening=True), "", "door" in m[0].lower()))
        check = "The post doesn't say AM or PM." if found else ""
    else:
        check = ""
        if all(door for *_, door in found):  # "Doors 7pm, show at 8"
            later = [clock(m["t"], evening=True) for m in BARE.finditer(text) if "door" not in m[0].lower()]
            found += [(t, "", False) for t in later]
    if not found:
        return "", "", ""
    start, end, door = next((f for f in found if not f[2]), found[0])
    return start, end, check or ("That's when doors open; no show time was given." if door else "")


def price_in(text: str) -> str:
    if re.search(r"\b(?:no cover|free (?:show|entry|admission|event|and open|to attend|to enter)|admission is free|always free|100% free|it's free|totally free)\b"
                 r"|(?:^|[|,/!.\n-])\s*free\s*(?:$|[|,/!.\n])", text, re.I):
        return "0"
    money = r"\$\s?(\d{1,3}(?:\.\d\d)?)\b"
    about = r"(?:cover|tickets?|tix|at the door|door|entry|adv(?:ance)?|admission|suggested|dos|presale)"
    found = re.findall(rf"{money}[^\n$]{{0,14}}?\b{about}\b|\b{about}\b[^\n$]{{0,14}}?{money}|(?:^|[|,\n])\s*{money}\s*(?=$|[|/\n-])", text, re.I)
    if not found:  # "10PM-2AM 21+ $10"
        found = [(n,) for line in text.split("\n") if re.search(CLOCK + r"|\d\+", line, re.I) for n in re.findall(money + r"\s*$", line)]
    amounts = [float(n) for groups in found for n in groups if n]
    return f"{min(amounts):g}" if amounts else ""


def title_in(line: str, spans=(), venue: str = "") -> str:
    """What's left of a line without its date, time, price and place."""
    for start, end, *_ in sorted(spans, reverse=True):
        line = line[:start] + " | " + line[end:]
    if line.startswith("@@place"):
        return ""
    line = re.sub(r"https?://\S+|\bwww\.\S+", " ", line)
    line = re.sub(r"(?:\b(?:doors?(?: open)?|show(?:time)?|music|starts?|from|at|kicks? off)\s*(?:at|:|@|-)?\s*)?" + f"(?:{TIMES.pattern})(?:\\s*(?:doors?|show)\\b)?",
                  " | ", line, flags=re.I)
    line = BARE.sub(" | ", line)
    line = re.sub(rf"\$\s?\d+(?:\.\d\d)?(?:\s*(?:cover|tickets?|tix|at the door|door|adv(?:ance)?|dos|suggested donation))?|\bno cover\b|\bfree (?:entry|admission)\b|\b(?:18|21)\s?\+|\ball ages\b|\b(?:every|each)\s+{WEEKDAY}(?!\w)|\bRSVP\b.*", " | ", line, flags=re.I)
    if venue:
        line = re.sub(rf"(?:\b(?:at|@)\s+)?(?:the\s+)?{re.escape(re.sub(r'^the ', '', venue, flags=re.I))}(?=\W|$)", " | ", line, flags=re.I)
    pieces = []
    for piece in re.split(r"\s*\|\s*", line):
        piece = re.sub(r"(?<!\w)#(\w+)", "", piece).strip(EDGES)
        while (shorter := FILLER.sub("", piece, count=1).strip(EDGES)) != piece:
            piece = shorter
        piece = re.sub(r"\s+(?:on|at|from|w|with|for|this|and|the|starting|starts)$", "", piece, flags=re.I).strip(EDGES)
        if len(re.findall(r"[^\W\d_]", piece)) >= 3 and not NEAR.fullmatch(piece) and not re.fullmatch(WEEKDAY, piece, re.I):
            pieces.append(piece)
    if not pieces:
        return ""
    title = pieces[0]
    if len(title) > 70:  # a sentence, not a name
        title = re.split(r"(?<=[.!?])\s|\s-\s|:\s", title)[0]
    title = title if len(title) <= 80 else title[:77].rsplit(" ", 1)[0] + "..."
    title = calm_title(title.strip(EDGES + "!"))
    title = re.sub(r"\b(?:Nye|Dj|Mc|Bbq|Vip|Diy|Edm|Lgbtq|R&b)\b", lambda m: m[0].upper(), title)
    return title[:1].upper() + title[1:]


def place_in(text: str, venues: list[str]) -> str:
    """A venue the site already knows, named in the post; else what follows the pin."""
    def named(where: str) -> str:
        best = ""
        for venue in venues:
            name = venue.split(",")[0].strip()
            short = re.sub(r"^the ", "", name, flags=re.I)
            m = re.search(rf"(?<!\w){re.escape(short)}(?!\w)", where, re.I) if len(short) >= 5 else None
            if m and m[0] != m[0].lower() and len(short) > len(best.split(",")[0]):  # "the jungle" isn't The Jungle
                best = venue
        return best

    pins = re.findall(r"@@place (.+)", text)
    for pin in pins:
        if known := named(pin):
            return known
    if known := named(text):
        return known
    return clean(pins[0]).strip(" .!")[:200] if pins else ""


# What Instagram and the phone put around a post; whole lines only.
AROUND = re.compile(
    r"(?:#\w+\s*)+|\d+\s?(?:w|d|h|m)|edited|follow(?:ing)?|message|verified|sponsored|suggested for you|see translation|reply|\W*more|\W+"
    r"|original audio|.* original audio|liked by .*|\d[\d,.]*[km]? (?:likes?|views?|comments?)|view (?:all|\d).*|view comments?|add a comment.*|and \d+ others?"
    r"|\d{1,2}:\d\d|\d{1,3}\s?%?|(?:\d[\d,.]*[km]?\s*)+|(?:5g\S*|lte)(?:\s*\d{1,3}%?)?|(?:[^\w$]+|[a-z])\s*\d[\d,.]*[km]?[a-z]?|posts?|explore|reels?|for you|instagram"
    r"|(?:boston|somerville|cambridge|brookline|medford|allston|brighton),? (?:massachusetts|ma)", re.I)
AGO = re.compile(r"(?:(\d+)|an?) (minute|hour|day|week)s? ago", re.I)


def handle_in(text: str) -> str:
    """The account, when the text starts with it (as on Instagram)."""
    first = next((line for line in text.split("\n") if line), "")
    first = re.sub(r"\s+(?:follow(?:ing)?|\d+\s?[wdhm])\b.*$", "", first, flags=re.I)
    return first.lstrip("@") if re.fullmatch(r"@?[a-z0-9_][a-z0-9_.]{2,29}", first) and re.search(r"[a-z]", first) else ""


NIGHTS = re.compile(r"(?:night|party|swap|show|bingo|jam|market|fest|sessions?|trivia|karaoke|brunch|social|ball)\W*", re.I)


def undress(lines: list[str], today: date) -> tuple[list[str], date]:
    """The post's own lines, without what's around them in a screenshot, and
    the day it was posted (today, when that isn't shown)."""
    posted, kept = today, []
    for line in lines:
        if ago := AGO.fullmatch(line):
            days = {"day": 1, "week": 7}.get(ago[2].lower(), 0) * int(ago[1] or 1)
            posted, line = today - timedelta(days=min(days, 60)), ""
        elif re.fullmatch(rf"{MONTH} \d{{1,2}}(?:, 20\d\d)?", line, re.I) and (found := dates_in(line, today)) and found[0][2] < today:
            posted, line = max(found[0][2], today - timedelta(days=60)), ""  # "December 18" under a caption
        kept.append("" if AROUND.fullmatch(line) else line)
    # "2/5" is which picture this is, unless it's the only date there.
    count = [i for i, line in enumerate(kept) if (m := re.fullmatch(r"(\d{1,2})/(\d{1,2})", line)) and int(m[1]) <= int(m[2]) <= 20]
    if any(dates_in(line, today) or EVERY.search(line) for i, line in enumerate(kept) if i not in count):
        for i in count:
            kept[i] = ""
    return kept, posted


def read_post(text: str, today: date, venues: list[str], spots: dict[str, dict]) -> list[dict]:
    """Draft events, in the order the post gives them. With no date at all,
    one draft with whatever else was found."""
    text = plain(text)[:6000]
    lines, posted = undress(text.split("\n"), today)
    screenshot = sum(bool(line and AROUND.fullmatch(line) and not line.startswith("#")) for line in text.split("\n")) >= 3
    # The account: at the top, or the name on its own line that the caption starts with again.
    handle = next((line for i, line in enumerate(lines) if handle_in(line) and any(
        later.startswith(line + " ") for later in lines[i + 1:])), "") or handle_in("\n".join(lines))
    links = re.findall(r"https?://[^\s)]+", text)
    if handle:
        lines = [re.sub(rf"^@?{re.escape(handle)}(?=\W|$)(?: follow(?:ing)?$)?[^\w$]*", "", line, flags=re.I) for line in lines]
    body = "\n".join(lines)
    accounts = [handle, *re.findall(r"@([a-z0-9_.]{3,30})", body, re.I)]
    spot = next(((h.lower().rstrip("."), spots[h.lower().rstrip(".")]) for h in accounts if h and h.lower().rstrip(".") in spots), None)
    place = place_in(body, venues) or (spot[1]["venue"] if spot else "")
    name = place.split(",")[0]

    usable = [(i, line) for i, line in enumerate(lines) if line and not NOT_EVENTS.search(line)]
    dated = [(i, d) for i, line in usable for d in dates_in(line, today)]
    every = [(i, m) for i, line in usable for m in EVERY.finditer(line)] if not dated else []
    if not dated and not every:
        dated = [(i, d) for i, line in usable for d in near_dates(line, posted)]
    by_line: dict[int, list] = {}
    seen = set()
    for i, d in dated:
        by_line.setdefault(i, []).append(d)
        seen.add(d[2])

    def draft(chunk: list[int], spans: list, day: str, check: str, weekly: str = "", whole: bool = False) -> dict:
        words = "\n".join(lines[i] for i in chunk)
        start, end, doubt = times_in(cut(words, lines, chunk, by_line))
        if not start and not whole:  # a line-up often gives one time for every night
            start, end, doubt = times_in(cut(body, lines, range(len(lines)), by_line)) if len(set(re.findall(CLOCK, body, re.I))) == 1 else ("", "", "")
        title = ""
        own = [i for i in chunk if by_line.get(i)] if not whole else []
        for i in chunk if screenshot and whole else [*own, *chunk]:  # a flyer's heading is above its date
            title = title_in(lines[i], by_line.get(i, []) if not weekly else [(m.start(), m.end()) for j, m in every if j == i], name)
            if title:
                after = lines[i + 1] if i + 1 < len(lines) else ""
                if screenshot and len(title.split()) <= 3 and NIGHTS.fullmatch(after):  # LIVE JAZZ / NIGHT
                    title = calm_title(f"{title} {after.strip(EDGES + '!')}".upper()) if lines[i].isupper() else f"{title} {after}"
                break
        note = ["That date has passed." if day and day < today.isoformat() else "", check, doubt, "" if start else "No start time found.", "" if place else "No place found."]
        about = re.sub(r"\s*\n\s*", "\n", re.sub(r"@@place ", "", re.sub(r"#\w+", "", words))).strip()
        about = re.sub(r"\s+", " ", about)
        return {"title": title, "date": day, "time": start, "end": end, "venue": place, "handle": handle or (spot[0] if spot else ""),
                "url": links[0].rstrip(".,!") if links else "", "price": price_in(words),
                "details": about if len(about) <= 280 else about[:277].rsplit(" ", 1)[0] + "...",
                "weekly": weekly, "check": [n for n in note if n]}

    everything = [i for i, line in enumerate(lines) if line]
    if every:
        found, drafts = {}, []
        for i, m in every:
            found.setdefault(weekday_of(m["a"] or m["b"] or m["c"]), i)
        several = len(set(found.values())) > 1
        for day, i in found.items():
            drafts.append(draft([i] if several else everything, [], "", "", weekly=WEEKDAYS[day], whole=not several))
        return drafts
    if len(seen) <= 1:
        first = next(iter(dated), None)
        return [draft(everything, [], first[1][2].isoformat() if first else "", first[1][3] if first else "No date found.", whole=True)] if everything else []

    # A line-up. Each date takes the lines that go with it.
    starts = sorted(by_line)
    alone = [i for i in starts if not title_in(lines[i], by_line[i], name)]
    before = alone and len(alone) == len(starts) and starts[0] > 0 and lines[starts[0] - 1] and (
        starts[-1] == everything[-1] or not any(lines[starts[-1] + 1:starts[-1] + 2]) or not lines[starts[0] + 1])
    drafts, used = [], set()
    for n, i in enumerate(starts):
        if before:
            low = starts[n - 1] + 1 if n else max((j + 1 for j in range(i) if not lines[j]), default=0)
            chunk = [j for j in range(low, i + 1) if lines[j]]
        else:
            chunk = [i]
            for j in range(i + 1, starts[n + 1] if n + 1 < len(starts) else len(lines)):
                if not lines[j]:
                    break
                chunk.append(j)
        for span in by_line[i]:
            if span[2] in used:
                continue
            used.add(span[2])
            keep, by_line[i] = by_line[i], by_line[i]
            drafts.append(draft(chunk, [span], span[2].isoformat(), span[3]))
    return drafts[:20]


def cut(words: str, lines: list[str], chunk, by_line: dict) -> str:
    """The text without its dates, so "Jan 7 - 10pm" isn't read as a range of times."""
    out = []
    for i in chunk:
        line = lines[i]
        for start, end, *_ in sorted(by_line.get(i, []), reverse=True):
            line = line[:start] + "\n" + line[end:]
        out.append(line)
    return "\n".join(out)


# ------------------------------------------------------------------ storage

DETAILS = ("title", "date", "time", "end", "venue", "url", "category", "price", "details")


def one_time_details(data: dict, config: dict) -> dict:
    """One event from the website's form, checked."""
    def text(key, limit):
        return clean(str(data.get(key) or ""))[:limit]

    title, venue = text("title", 120), text("venue", 200)
    if not (title and venue):
        raise ValueError("a name and a venue (with its address) are needed")
    try:
        day = date.fromisoformat(str(data.get("date") or ""))
    except ValueError:
        raise ValueError("pick a date") from None
    times = {key: str(data.get(key) or "") for key in ("time", "end")}
    if not all(t == "" or re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t) for t in times.values()):
        raise ValueError("times should look like 19:30")
    if not times["time"]:
        raise ValueError("a start time is needed")
    if data.get("category") not in config["categories"]:
        raise ValueError("pick a category")
    url = str(data.get("url") or "").strip()[:500]  # only ever a link; it isn't fetched
    if url and not re.fullmatch(r"https?://[^\s<>\"]+", url):
        raise ValueError("the link should start with https://")
    price = str(data.get("price") if data.get("price") is not None else "").strip().lstrip("$")
    if price and not re.fullmatch(r"\d{1,4}(\.\d{1,2})?", price):
        raise ValueError("price should be a number, or 0 for free")
    found = {"title": title, "date": day.isoformat(), **times, "venue": venue, "url": url,
             "category": data["category"], "price": price, "details": text("details", 500)}
    return {k: v for k, v in found.items() if v}


def items(flags) -> dict[str, dict]:
    return {k.split(":", 1)[1]: v for k, v in flags.for_user(SITE).items() if k.startswith("once:")}


def listing(flags) -> list[dict]:
    """For the website's list and form, soonest first; `event` is its id on the calendar."""
    rows = [{"id": key, "event": Event(SOURCE, key, "", date.min, "", "").key, **{k: v[k] for k in DETAILS if k in v}}
            for key, v in items(flags).items()]
    return sorted(rows, key=lambda r: (r["date"], r["time"]))


def store(flags, item_id: str | None, details: dict, user: str, now: datetime) -> str:
    today = now.astimezone(TZ).date()
    for key, old in items(flags).items():
        if key != item_id and old["date"] < (today - timedelta(days=KEEP_PAST)).isoformat():
            flags.put(SITE, f"once:{key}", None)
    item_id = item_id or f"{today:%Y%m%d}-{secrets.token_hex(4)}"
    flags.put(SITE, f"once:{item_id}", {**details, "added_by": user, "saved_at": now.isoformat(timespec="seconds")})
    return item_id


def remember_spot(flags, handle: str, details: dict) -> None:
    handle = str(handle or "").lower().strip("@. ")
    if re.fullmatch(r"[a-z0-9_.]{3,30}", handle):
        flags.put(SITE, f"spot:{handle}", {"venue": details["venue"]})


def spots(flags) -> dict[str, dict]:
    return {k.split(":", 1)[1]: v for k, v in flags.for_user(SITE).items() if k.startswith("spot:")}


def source(flags) -> dict:
    """The settings for the "one-time" source, or {} when there's nothing in it."""
    rows = items(flags)
    # backup: when the venue lists the same event itself, its version is kept.
    return {"type": "once", "category": "other", "rows": rows, "backup": True, "allow_empty": True} if rows else {}


def once(name: str, settings: dict, window) -> list[Event]:
    """Events added one at a time on the website."""
    events = []
    for key, row in settings["rows"].items():
        day = date.fromisoformat(row["date"])
        if not window.has(day):
            continue
        start, end = at(day, row["time"]), None
        if row.get("end"):
            end = at(day, row["end"])
            end = end if end > start else at(day + timedelta(days=1), row["end"])
        events.append(Event(source=name, uid=key, title=row["title"], start=start, end=end, venue=row["venue"],
                            url=row.get("url", ""), details=row.get("details", ""), category=row["category"],
                            price=float(row["price"]) if row.get("price") else None))
    return events
