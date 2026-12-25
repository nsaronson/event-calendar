"""Build social_calendar/storage/areas.json: neighborhood outlines for Boston, Cambridge, Somerville.

Run rarely (the cities change these maybe once a decade):

    uv run --no-project --python 3.13 --with pyshp --with pyproj --with certifi scripts/build_areas.py

Sources (all public domain / PDDL):
- Boston: BPDA Neighborhood Boundaries, data.boston.gov
- Cambridge: CDD Commercial Districts (the squares: Central, Harvard, Inman...)
  checked first, then CDD Neighborhoods, github.com/cambridgegis/cambridgegis_data
- Somerville: Neighborhoods, data.somervillema.gov (n5md-vqta), shapefile in
  Massachusetts State Plane feet, converted to latitude/longitude here.
"""
from __future__ import annotations

import io
import json
import ssl
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "social_calendar" / "storage" / "areas.json"
UA = {"User-Agent": "social-calendar/1.0 (personal event calendar)"}
BOSTON = ("https://data.boston.gov/dataset/bf1a7b50-4c72-4637-b0fa-11d632e3aff1/resource/"
          "e5849875-a6f6-4c9c-9d8a-5048b0fbd03e/download/boston_neighborhood_boundaries.geojson")
CAMBRIDGE = ("https://raw.githubusercontent.com/cambridgegis/cambridgegis_data/main/"
             "Boundary/CDD_Neighborhoods/BOUNDARY_CDDNeighborhoods.geojson")
CAMBRIDGE_SQUARES = ("https://raw.githubusercontent.com/cambridgegis/cambridgegis_data/main/"
                     "CDD/Commercial_Districts/CDD_CommercialDistricts.geojson")
SOMERVILLE = "https://data.somervillema.gov/download/n5md-vqta/application/zip"
# Everyday names for Cambridge's squares (its commercial districts).
SHORT = {"Porter Square/North Massachusetts Ave": "Porter Square",
         "Huron Village/Observatory Hill": "Huron Village",
         "Lower Massachusetts Ave": "Lower Mass Ave"}


class _KeepRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # handled below


def get(url: str) -> bytes:
    """Fetch, following redirects by hand: Boston's goes to a signed S3 link written
    with ':443', and sending that port in the Host header breaks the signature."""
    import certifi  # Somerville's certificate chain isn't in Python's default store here

    context = ssl.create_default_context(cafile=certifi.where())
    opener = urllib.request.build_opener(_KeepRedirect, urllib.request.HTTPSHandler(context=context))
    for _ in range(5):
        try:
            with opener.open(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code not in (301, 302, 303, 307, 308):
                raise
            url = urllib.parse.urljoin(url, e.headers["Location"]).replace(".com:443/", ".com/")
    raise RuntimeError("too many redirects")


def simplify(ring: list, tolerance: float = 0.00004) -> list:
    """Douglas-Peucker; ~4 m is far finer than any venue lookup needs."""
    if len(ring) < 4:
        return ring

    def far(points):
        (x1, y1), (x2, y2) = points[0], points[-1]
        dx, dy = x2 - x1, y2 - y1
        length = (dx * dx + dy * dy) ** 0.5 or 1e-12
        best, at = 0.0, 0
        for i in range(1, len(points) - 1):
            x, y = points[i]
            d = abs(dy * x - dx * y + x2 * y1 - y2 * x1) / length
            if d > best:
                best, at = d, i
        return best, at

    def walk(points):
        best, at = far(points)
        if best <= tolerance:
            return [points[0], points[-1]]
        return walk(points[: at + 1])[:-1] + walk(points[at:])

    # A closed ring starts and ends on the same point: split it at the point
    # farthest from the start, simplify each half, and join them.
    x0, y0 = ring[0]
    at = max(range(len(ring)), key=lambda i: (ring[i][0] - x0) ** 2 + (ring[i][1] - y0) ** 2)
    out = walk(ring[: at + 1])[:-1] + walk(ring[at:])
    return [[round(x, 5), round(y, 5)] for x, y in out]


def polygons(geometry: dict) -> list:
    """Always a list of polygons, each a list of rings of [lon, lat]."""
    if geometry["type"] == "Polygon":
        return [geometry["coordinates"]]
    return geometry["coordinates"]


def from_geojson(city: str, data: bytes, name_field: str) -> list[dict]:
    areas = []
    for feature in json.loads(data)["features"]:
        shapes = [[simplify(ring) for ring in poly] for poly in polygons(feature["geometry"])]
        name = feature["properties"][name_field]
        areas.append({"city": city, "name": SHORT.get(name, name), "shapes": shapes})
    return areas


def somerville() -> list[dict]:
    import shapefile
    from pyproj import Transformer

    with tempfile.TemporaryDirectory() as folder:
        zipfile.ZipFile(io.BytesIO(get(SOMERVILLE))).extractall(folder)
        shp = next(Path(folder).rglob("*.shp"))
        to_degrees = Transformer.from_crs(shp.with_suffix(".prj").read_text(), "EPSG:4326", always_xy=True)
        reader = shapefile.Reader(str(shp))
        areas = []
        for shape, record in zip(reader.shapes(), reader.records()):
            starts = list(shape.parts) + [len(shape.points)]
            rings = [[list(to_degrees.transform(x, y)) for x, y in shape.points[a:b]]
                     for a, b in zip(starts, starts[1:])]
            # Shapefile rings aren't grouped into polygons; even-odd testing over
            # all rings of one shape gives the right answer anyway.
            areas.append({"city": "Somerville", "name": record["NBHD"],
                          "shapes": [[simplify(r) for r in rings]]})
        return areas


def main() -> None:
    areas = (from_geojson("Boston", get(BOSTON), "name")
             + from_geojson("Cambridge", get(CAMBRIDGE_SQUARES), "DistName")  # first: more specific
             + from_geojson("Cambridge", get(CAMBRIDGE), "NAME")
             + somerville())
    OUT.write_text(json.dumps({"_sources": __doc__.split("Sources")[1].strip(), "areas": areas},
                              separators=(",", ":")))
    print(f"{len(areas)} neighborhoods, {OUT.stat().st_size // 1024} KB -> {OUT}")


if __name__ == "__main__":
    main()
