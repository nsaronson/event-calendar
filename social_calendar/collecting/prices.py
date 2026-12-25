"""Free and cheap nights.

Only what an event actually says: a price from the source, or plain wording
in its title or description ("free", "no cover", "pay what you can"). No
guessing from the venue type. The result goes in Event.deal:

    "Free", "Pay what you can", "No cover", "$12", or "" (nothing known / not cheap)
"""
from __future__ import annotations

import re

from ..model import Event

CHEAP_AT = 12  # dollars: at or under this counts as cheap (a regular movie ticket is ~$15)

PWYC = re.compile(r"\b(pay[- ]what[- ]you[- ](can|wish|want)|pwyc|sliding[- ]scale|donation[- ]based|suggested donation)\b", re.I)
NO_COVER = re.compile(r"\bno cover\b", re.I)
FREE = re.compile(
    r"(?<!\w)(free (admission|entry|show|event|and open|& open|to (attend|the public|all))|admission(:| is)? free"
    r"|free\s*$|^free(?!\w)|it'?s free|always free|totally free|free night|free to play|free to join)(?!\w)"
    r"|\(free\)|- free(?!\w)|(?<!\w)free!",
    re.I | re.M,
)
# "free" that doesn't mean $0: "gluten-free", "free parking", "free drink with ticket"
NOT_FREE = re.compile(r"\b(gluten|dairy|sugar|alcohol|smoke|stress|hands|duty|tax)[- ]free\b|free (parking|drink|shot|beer|popcorn|gift|t-shirt|poster)", re.I)


def deal(event: Event) -> str:
    """Dollar amounts only come from a source's own price field: amounts in
    descriptions are too often prizes or drink specials ("$10 gift card")."""
    parts = [p for p in (event.title, event.details, event.text) if p]
    if event.price == 0:
        return "Free"
    if any(PWYC.search(p) for p in parts):
        return "Pay what you can"
    if any(NO_COVER.search(p) for p in parts):
        return "No cover"
    if event.price is None and any(FREE.search(NOT_FREE.sub("", p)) for p in parts):
        return "Free"
    if event.price is not None and 0 < event.price <= CHEAP_AT:
        return f"${event.price:g}"
    return ""


def mark(events: list[Event]) -> None:
    for event in events:
        event.deal = deal(event)
