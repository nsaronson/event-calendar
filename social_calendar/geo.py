"""Map coordinates for venues and home addresses, for distances.

Order of preference for a venue:
1. Coordinates the source supplied (TriviaNearMe does).
2. A fixed entry in config.toml [places], matched on the venue name.
3. The US Census Bureau's address lookup (free, no key) on the street address.
Results are cached, so each venue is looked up once.
"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
from urllib.parse import urlencode

from .http import fetch_json

LOCAL = Path(__file__).resolve().parent.parent / ".data" / "places.json"
CENSUS = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"


def census_match(address: str) -> dict | None:
    """Street address to {"lat", "lon", "matched"}, or None if not found."""
    query = urlencode({"address": address, "benchmark": "Public_AR_Current", "format": "json"})
    matches = fetch_json(f"{CENSUS}?{query}")["result"]["addressMatches"]
    if not matches:
        return None
    point = matches[0]["coordinates"]
    return {"lat": round(point["y"], 5), "lon": round(point["x"], 5), "matched": matches[0]["matchedAddress"]}


def census(address: str) -> tuple[float, float] | None:
    found = census_match(address)
    return (found["lat"], found["lon"]) if found else None


def street_address(venue: str) -> str | None:
    """'Goofs Comedy Club, 432 McGrath Hwy, Somerville, MA' -> '432 McGrath Hwy, Somerville, MA'."""
    parts = [p.strip() for p in venue.split(",")]
    for i, part in enumerate(parts):
        if re.match(r"\d+[A-Za-z]?\s+\S", part):
            return ", ".join(parts[i:])
    return None


def miles(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h))


class LocalPlaces:
    def __init__(self, path: Path = LOCAL):
        self.path = path

    def load(self) -> dict:
        return json.loads(self.path.read_text()) if self.path.exists() else {}

    def save(self, places: dict) -> None:
        self.path.parent.mkdir(exist_ok=True)
        self.path.write_text(json.dumps(places, indent=1, sort_keys=True))


class SsmPlaces:
    """The cache is small (one line per venue), so one Parameter Store entry holds it."""

    def __init__(self, name: str, client=None):
        if client is None:
            import boto3

            client = boto3.client("ssm")
        self.name, self.client = name, client

    def load(self) -> dict:
        try:
            return json.loads(self.client.get_parameter(Name=self.name)["Parameter"]["Value"])
        except self.client.exceptions.ParameterNotFound:
            return {}

    def save(self, places: dict) -> None:
        self.client.put_parameter(
            Name=self.name, Value=json.dumps(places, separators=(",", ":")),
            Type="String", Tier="Advanced" if len(json.dumps(places)) > 4000 else "Standard",
            Overwrite=True,
        )


def get_places():
    prefix = os.environ.get("SSM_PREFIX")
    return SsmPlaces(f"{prefix}/places") if prefix else LocalPlaces()


def locate(events, config: dict, cache, lookup=census) -> dict:
    """Give each event a .geo; returns counts of how venues were found."""
    fixed = {name.lower(): (p["lat"], p["lon"]) for name, p in config.get("places", {}).items()}
    known = cache.load()
    counts = {"found": 0, "missing": 0}
    changed = False
    for event in events:
        if event.geo:
            continue
        name = event.venue.split(",")[0].strip().lower()
        if name in fixed:
            event.geo = fixed[name]
            continue
        address = street_address(event.venue)
        if not address:
            continue
        if address not in known:
            try:
                point = lookup(address)
            except Exception:  # lookup is a nice-to-have; never fail the run over it
                continue
            known[address] = list(point) if point else None
            changed = True
        if known[address]:
            event.geo = tuple(known[address])
    if changed:
        cache.save(known)
    counts["found"] = sum(1 for e in events if e.geo)
    counts["missing"] = len(events) - counts["found"]
    return counts
