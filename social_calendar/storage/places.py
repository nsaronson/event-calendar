"""Map coordinates for venues and home addresses, for distances.

Order of preference for a venue:
1. Coordinates the source supplied (TriviaNearMe does).
2. A fixed entry in config.toml [places], matched on the venue name.
3. The US Census Bureau's address lookup (free, no key) on the street address.
Results are cached, so each venue is looked up once.

City and neighborhood come from the map position:
- Boston, Cambridge, Somerville: the cities' own neighborhood outlines
  (areas.json, built by scripts/build_areas.py).
- Anywhere else: the Census Bureau's town for that point, cached.
"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
from urllib.parse import urlencode

from ..collecting.fetching import fetch_json

LOCAL = Path(__file__).resolve().parent.parent.parent / ".data" / "places.json"
CENSUS = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
CENSUS_AREA = "https://geocoding.geo.census.gov/geocoder/geographies/coordinates"
AREAS = Path(__file__).resolve().parent / "areas.json"
_areas = None


def _inside(lon: float, lat: float, rings: list) -> bool:
    """Even-odd ray test over all rings, so holes work."""
    inside = False
    for ring in rings:
        for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
            if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
                inside = not inside
    return inside


def neighborhood(point: tuple[float, float]) -> tuple[str, str] | None:
    """(city, neighborhood) from the city outlines, or None outside them."""
    global _areas
    if _areas is None:
        _areas = []
        for area in json.loads(AREAS.read_text())["areas"]:
            xs = [x for poly in area["shapes"] for ring in poly for x, _ in ring]
            ys = [y for poly in area["shapes"] for ring in poly for _, y in ring]
            _areas.append((min(xs), max(xs), min(ys), max(ys), area))
    lat, lon = point
    for x0, x1, y0, y1, area in _areas:
        if x0 <= lon <= x1 and y0 <= lat <= y1 and any(_inside(lon, lat, p) for p in area["shapes"]):
            return area["city"], area["name"]
    return None


def census_town(point: tuple[float, float]) -> str | None:
    """'Brookline town' -> 'Brookline'."""
    query = urlencode({"x": point[1], "y": point[0], "benchmark": "Public_AR_Current",
                       "vintage": "Current_Current", "layers": "County Subdivisions", "format": "json"})
    found = fetch_json(f"{CENSUS_AREA}?{query}")["result"]["geographies"].get("County Subdivisions") or []
    if not found:
        return None
    return re.sub(r"\s+(town|city|Town|City)$", "", found[0]["NAME"])


def area_of(point, known: dict, town=census_town) -> tuple[str, str]:
    """(city, neighborhood); neighborhood is '' outside Boston/Cambridge/Somerville."""
    inside = neighborhood(point)
    if inside:
        return inside
    key = f"town:{point[0]:.4f},{point[1]:.4f}"
    if key not in known:
        try:
            known[key] = town(point) or ""
        except Exception:  # a nice-to-have; try again next run
            return "", ""
    return known[key], ""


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


def locate(events, config: dict, cache, lookup=census, town=census_town) -> dict:
    """Give each event a .geo, .city and .neighborhood; returns counts.

    config [neighborhoods] overrides the neighborhood by venue name (prefix match).
    """
    fixed = {name.lower(): (p["lat"], p["lon"]) for name, p in config.get("places", {}).items()
             if "lat" in p}
    renamed = {name.lower(): hood for name, hood in config.get("neighborhoods", {}).items()}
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
    before = len(known)
    for event in events:
        if event.geo:
            event.city, event.neighborhood = area_of(event.geo, known, town)
            venue = event.venue.split(",")[0].strip().lower()
            for name, hood in renamed.items():
                if venue.startswith(name):
                    event.neighborhood = hood
    changed = changed or len(known) != before
    if changed:
        cache.save(known)
    counts["found"] = sum(1 for e in events if e.geo)
    counts["missing"] = len(events) - counts["found"]
    return counts
