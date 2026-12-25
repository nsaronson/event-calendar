"""What an event is, in a sentence or three: Event.about.

Readers put a site's own description in `about` just as they find it (HTML is
fine). settle() then makes it a short plain excerpt, leaving out what isn't
about the show: ticket policies, door times, a repeat of the title.
"""
from __future__ import annotations

import html
import re
from functools import lru_cache

from ..storage.flags import name_key
from ..model import Event

LIMIT = 300
SHORTEST = 25  # less than this ("Live music", "with Pat!") says too little to repeat under the title

BREAKS = re.compile(r"<(?:br|/?(?:p|div|li|ul|ol|h\d|tr|td|section|blockquote))\b[^>]*>", re.I)
TAG = re.compile(r"</?[a-z][^<>]*>|<!--.*?-->", re.I | re.S)
ENDING = re.compile(r"([.!?…][\"”’')]*)\s+(?=[\"“‘'(]?[A-Z0-9¡¿])")
# "Dr. King", "John C. Reilly", "feat. DJ X": not the end of a sentence.
SHORT_FORM = re.compile(r"(?:\b(?:Dr|Mrs?|Ms|St|Jr|Sr|vs|ft|feat|No)|\b[A-Z]|\.\.)\.$")
NO_SPACE = re.compile(r"(?<=[a-z]{3}[.!?])(?=[A-Z][a-z])")  # "...by the sea.When Mona"

MID_LINE = re.compile(r"\bIMPORTANT TO KNOW\b|\*\s*DISCLAIMER\b|\bARTIST BIOS?:\s*$")  # small print run on after the text
# From a line like these on, it's all small print.
SMALL_PRINT = re.compile(
    r"\W*(social media|timeline|age (limit|restrictions?)|id|refund policy|refunds|ada access\w*|accessibility|vip (details|packages?|tickets?)"
    r"|important (to know|note|information)|disclaimer|ticket(ing)? (policy|policies|info\w*)|parking|members make it happen"
    r"|covid\S*( policy)?|house rules|the bar)\b\s*(:|\W*$)|\W*(important to know|members make it happen)\b", re.I)
# Single sentences that aren't about the show.
NOT_ABOUT = re.compile(
    r"^\W*(vip\b|\w+day, \w{3} \d{1,2}, \d|artist bios?:?\W*$|read (more|less)|learn more|more info(rmation)?|view more|buy tickets|get (your )?tickets|tickets? (are |is )?(on sale|available|from|start|cost|\$)"
    r"|tickets?:|click here|doors?\b.{0,20}\d|show(time)?s?( starts?)?( at)?:? \d|overview|event (details|information|description)|about the (show|event|artist)"
    r"|age restriction|all ages|(16|18|21) ?\+|\d\d (and|&) (over|up|older)|presented by|please (arrive|note|be aware|bring|call|email|visit)"
    r"|(advance )?registration (is )?(required|requested|recommended)|rsvp|sign up|register\b|follow (us|@)|sponsored (in part )?by)"
    r"|^.{0,60}\bpresents?\W*$|(from|of) (each|every) ticket|shout syndicate"  # the Sinclair's ticket donation
    r"|\b(rescheduled|previously purchased)\b|\bVIP (ticket|package|upgrade)s?\b|^\W*watch .{0,30}\b(video|trailer)\b.{0,12}$"
    r"|no (refunds|exchanges)|non-?refundable|item (suggested )?minimum|service (and handling )?fees|guarantee (your )?seat|box office (is|opens|hours|at)\b|the box office"
    r"|(become|join as) a member|https?://\S+\W*$|^before taking this"
    r"|^[^.]*(\$\d|\bdoors\b|\badmission\b)[^.]* / |^[^.]* / [^.]*(\$\d|\bdoors\b|\bstart\b)", re.I)  # "$15 / 7pm doors / seated"


def plain_lines(markup: str) -> list[str]:
    """The text, a line for each block of the page."""
    text = markup[:20_000]  # plenty, and a huge page would be slow
    for _ in range(2):  # some sites escape their tags twice over
        text = html.unescape(TAG.sub("", BREAKS.sub("\n\n", text)))
    text = NO_SPACE.sub(" ", MID_LINE.split(text)[0])
    lines = (re.sub(r"[\s\u200b\ufeff]+", " ", line).strip() for line in re.split(r"\n\s*\n|\r\n?\s*\r?\n?", text))
    return [line for line in lines if line]


def without_title(line: str, title: str) -> str:
    """"Bob Marley Live As a comedian..." keeps its words; a line that only says the title goes."""
    said, name = name_key(line), name_key(title)
    if not name:
        return line
    left = said.replace(name, "", 1)
    if name in said and len(left) < 25 and not re.search(r"[.!?]$", line.replace(title, "").strip()):
        return ""
    if line.lower().startswith(title.lower()) and re.match(r"\s*[|:–—-]+\s", line[len(title):]):
        return line[len(title):].lstrip(" |:–—-")
    return line


def sentences_of(line: str) -> list[str]:
    found, start = [], 0
    for end in ENDING.finditer(line):
        if not SHORT_FORM.search(line[max(start, end.end(1) - 8):end.end(1)]):
            found.append(line[start:end.end(1)])
            start = end.end()
    return [*found, line[start:]]


def joined(sentences: list[str]) -> str:
    """One run of text; a heading or list item, with no full stop, gets a dot after it."""
    ends = lambda s: re.search(r"[.!?…:;,][\"”’')]*$", s)
    return "".join(s if i == len(sentences) - 1 else f"{s} " if ends(s) else f"{s} · " for i, s in enumerate(sentences))


def cut(sentences: list[str]) -> str:
    """As many whole sentences as fit, or the text cut at a word."""
    kept, whole = "", joined(sentences)
    for count in range(1, len(sentences) + 1):
        if len(longer := joined(sentences[:count])) > LIMIT:
            break
        kept = longer
    if kept == whole or len(kept) >= LIMIT * 0.4:
        return kept
    return whole[:LIMIT - 1].rsplit(" ", 1)[0].rstrip(" ,;:–—-(") + "…"


@lru_cache(maxsize=4096)  # a run has the same words for every performance
def excerpt(markup: str, title: str = "") -> str:
    """A short plain-text excerpt, or "" when nothing useful is left."""
    sentences = []
    for line in plain_lines(markup):
        if SMALL_PRINT.match(line):
            break
        sentences += [s for s in sentences_of(without_title(line, title)) if s and not NOT_ABOUT.search(s)]
    found = re.sub(r"\s*\.\.\.$", "…", cut(sentences))
    return found if len(found) >= SHORTEST and name_key(found) != name_key(title) else ""


def without_blurb(details: str, markup: str) -> str:
    """`details` less the description, for readers that give it in both."""
    whole = " ".join(re.sub(r"<[^>]+>", " ", html.unescape(markup)).split())
    parts = details.split(" · ")
    for first in range(len(parts)):
        for last in range(len(parts), first, -1):
            piece = " ".join(" · ".join(parts[first:last]).split())
            if piece and (piece == whole or len(piece) >= 100 and whole.startswith(piece)):
                return " · ".join(parts[:first] + parts[last:])
    return details


def settle(events: list[Event]) -> None:
    for event in events:
        given = event.about if isinstance(event.about, str) else ""  # odd data mustn't stop the sync
        event.about = excerpt(given, event.title)
        if event.about:
            event.details = without_blurb(event.details, given)
