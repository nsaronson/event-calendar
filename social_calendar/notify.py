"""Email people when something they starred or are going to changes.

Sent with Amazon SES from NOTIFY_FROM (the alert address). Without it (on this
computer) the emails are printed instead. People can turn these off in their Profile.
"""
from __future__ import annotations

import os
from datetime import datetime

from .model import TZ

PROFILE = "profile"


def when(item: dict) -> str:
    if item.get("all_day"):
        return datetime.fromisoformat(item["start"][:10]).strftime("%a %b %-d")
    return datetime.fromisoformat(item["start"]).astimezone(TZ).strftime("%a %b %-d, %-I:%M %p")


def describe(change: dict) -> str:
    old, new = change["old"], change["new"]
    head = f"{old['title']} ({old['venue'].split(',')[0]}, {when(old)})"
    if change["kind"] == "gone":
        return f"{head}\n  No longer listed by the venue: it may be cancelled, moved or sold out.\n  {old['url']}"
    if change["kind"] == "back":
        return f"{head}\n  Listed again.\n  {new['url']}"
    notes = []
    if when(old) != when(new) or old.get("end") != new.get("end"):
        notes.append(f"Time: {when(old)} -> {when(new)}")
    if old["title"] != new["title"]:
        notes.append(f"Now called: {new['title']}")
    if old["venue"] != new["venue"]:
        notes.append(f"Place: {new['venue']}")
    return head + "".join(f"\n  {n}" for n in notes) + f"\n  {new['url']}"


def messages(changes: list[dict], everyone: dict) -> dict[str, list[str]]:
    """{email: [descriptions]} for people with a star or "going" on a changed event."""
    out: dict[str, list[str]] = {}
    for user, marks in everyone.items():
        if user.startswith("_") or marks.get(PROFILE, {}).get("emails", True) is False:
            continue
        for change in changes:
            flag = marks.get(change["id"], {})
            if flag.get("star") or flag.get("going"):
                out.setdefault(user, []).append(("[Going] " if flag.get("going") else "") + describe(change))
    return out


def send_all(changes: list[dict], flags, ses=None) -> int:
    if not changes:
        return 0
    found, failed = messages(changes, flags.everyone()), []
    sender, site = os.environ.get("NOTIFY_FROM"), os.environ.get("SITE_URL", "")
    for user, items in found.items():
        subject = f"Go Do Something: {len(items)} change{'s' if len(items) != 1 else ''} to your plans"
        body = ("Something you starred or are going to has changed:\n\n" + "\n\n".join(items)
                + (f"\n\nSee everything: {site}" if site else "")
                + "\n\nTurn these emails off in your Profile on the site.")
        if not sender:
            print(f"--- email to {user}: {subject}\n{body}\n")
            continue
        if ses is None:
            import boto3

            ses = boto3.client("ses")
        try:
            ses.send_email(Source=sender, Destination={"ToAddresses": [user]},
                           Message={"Subject": {"Data": subject}, "Body": {"Text": {"Data": body}}})
        except Exception as error:  # one address that can't be reached mustn't stop the rest
            failed.append(error)
    if failed and len(failed) == len(found):
        raise failed[0]
    if failed:
        print(f"change emails that couldn't be sent: {len(failed)} ({type(failed[0]).__name__})")
    return len(found) - len(failed)
