"""The few Google Calendar calls we need."""
from __future__ import annotations

import json
import time
import urllib.error
from urllib.parse import quote, urlencode

from .http import fetch, fetch_json

# Only allows access to calendars this app created, never your own calendars.
SCOPE = "https://www.googleapis.com/auth/calendar.app.created"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/calendar/v3"


class Gone(Exception):
    """The calendar or event no longer exists."""


class Conflict(Exception):
    """An event with this id already exists (possibly deleted)."""


class Calendar:
    def __init__(self, login: dict):
        form = {k: login[k] for k in ("client_id", "client_secret", "refresh_token")}
        body = urlencode({**form, "grant_type": "refresh_token"}).encode()
        try:
            self.token = fetch_json(TOKEN_URL, method="POST", data=body)["access_token"]
        except urllib.error.HTTPError as error:
            if error.code in (400, 401):
                raise RuntimeError(
                    "Google login was rejected. Run scripts/authorize.py again, then deploy. "
                    "If this happens weekly, the Google app is still in Testing mode."
                ) from error
            raise

    def call(self, method: str, path: str, body: dict | None = None, **query) -> dict:
        url = f"{API}{path}" + (f"?{urlencode(query)}" if query else "")
        headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}
        data = json.dumps(body).encode() if body is not None else None
        for attempt in range(6):
            try:
                text = fetch(url, method=method, data=data, headers=headers)
                return json.loads(text) if text else {}
            except urllib.error.HTTPError as error:
                if error.code in (404, 410):
                    raise Gone(path) from error
                if error.code == 409:
                    raise Conflict(path) from error
                detail = error.read().decode("utf-8", "replace")
                if error.code == 403 and "ateLimitExceeded" in detail and attempt < 5:
                    time.sleep(2**attempt)
                    continue
                raise RuntimeError(f"Google {method} failed ({error.code}): {detail[:300]}") from error
        raise AssertionError("unreachable")

    def create_calendar(self, name: str) -> str:
        body = {
            "summary": name,
            "description": "Filled in automatically by social-calendar.",
            "timeZone": "America/New_York",
        }
        return self.call("POST", "/calendars", body)["id"]

    def rename_calendar(self, calendar: str, name: str) -> None:
        self.call("PATCH", f"/calendars/{quote(calendar)}", {"summary": name})

    def events(self, calendar: str, time_min: str) -> list[dict]:
        """Upcoming events, including deleted ones (status 'cancelled')."""
        items, token = [], None
        while True:
            query = {"timeMin": time_min, "showDeleted": "true", "maxResults": 2500}
            if token:
                query["pageToken"] = token
            page = self.call("GET", f"/calendars/{quote(calendar)}/events", **query)
            items += page.get("items", [])
            token = page.get("nextPageToken")
            if not token:
                return items

    def insert(self, calendar: str, body: dict) -> None:
        self.call("POST", f"/calendars/{quote(calendar)}/events", body)

    def update(self, calendar: str, body: dict) -> None:
        self.call("PUT", f"/calendars/{quote(calendar)}/events/{body['id']}", body)

    def patch(self, calendar: str, event_id: str, body: dict) -> None:
        self.call("PATCH", f"/calendars/{quote(calendar)}/events/{event_id}", body)

    def delete(self, calendar: str, event_id: str) -> None:
        self.call("DELETE", f"/calendars/{quote(calendar)}/events/{event_id}")
