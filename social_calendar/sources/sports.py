"""Home games, from the leagues' own schedules."""
from __future__ import annotations

from urllib.parse import urlencode

from ..collecting.fetching import fetch_json
from ..model import Event
from .helpers import Window, parse_time


def mlb(name: str, settings: dict, window: Window) -> list[Event]:
    team = settings["team_id"]
    query = urlencode(
        {"sportId": 1, "teamId": team, "startDate": window.first, "endDate": window.last}
    )
    data = fetch_json(f"https://statsapi.mlb.com/api/v1/schedule?{query}")
    events = []
    for game in (g for day in data["dates"] for g in day["games"]):
        venue = game["venue"]["name"]
        if game["teams"]["home"]["team"]["id"] != team or venue != settings["home_venue"]:
            continue
        # A postponed game stays listed on its old date alongside the new one.
        if game["status"]["detailedState"] in ("Postponed", "Cancelled"):
            continue
        tbd = game["status"].get("startTimeTBD")
        home, away = (game["teams"][side]["team"]["name"] for side in ("home", "away"))
        events.append(
            Event(
                source=name,
                uid=str(game["gamePk"]),
                title=f"{home} vs. {away}",
                start=parse_time(game["officialDate"] if tbd else game["gameDate"]),
                venue=venue,
                url=f"https://www.mlb.com/gameday/{game['gamePk']}",
            )
        )
    return events


def nhl(name: str, settings: dict, window: Window) -> list[Event]:
    team = settings["team"]
    data = fetch_json(f"https://api-web.nhle.com/v1/club-schedule-season/{team}/now")
    events = []
    for game in data["games"]:
        if game["homeTeam"]["abbrev"] != team or game.get("neutralSite"):
            continue
        if game.get("gameScheduleState", "OK") in ("PPD", "CNCL"):
            continue
        tbd = game.get("gameScheduleState") == "TBD"
        home, away = (
            f"{t['placeName']['default']} {t['commonName']['default']}"
            for t in (game["homeTeam"], game["awayTeam"])
        )
        events.append(
            Event(
                source=name,
                uid=str(game["id"]),
                title=f"{home} vs. {away}" + (" (preseason)" if game["gameType"] == 1 else ""),
                start=parse_time(game["gameDate"] if tbd else game["startTimeUTC"]),
                venue=game["venue"]["default"],
                url=f"https://www.nhl.com/gamecenter/{game['id']}",
            )
        )
    return events
