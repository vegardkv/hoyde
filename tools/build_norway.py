"""Build src/hoyde/norway_<epsg>.txt: for each zone, the patches that touch Norway.

    uv run --group tools tools/build_norway.py

The territory is Kartverket's national file of kommuner. The kommune polygons cover all the
land, and at sea they reach the line agreed with a neighbour where there is one, and otherwise
one nautical mile beyond the baseline (the line along the outermost islands and skerries). So
no land is left out; the cost is that a coastal patch with nothing but sea in it is still
downloaded once.

For each zone the territory is reprojected, clipped to what the zone's service covers (read
from its DescribeCoverage), and every patch whose square intersects what is left is written.
Rerun it when a kommune boundary at sea moves, which is rare. The lists are made from
Kartverket's data: CC BY 4.0, © Kartverket.
"""

import json
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import httpx
import numpy as np
import pyproj
import shapely
from shapely.geometry.base import BaseGeometry

from hoyde._patch import EPSG, PATCH_M, Patch
from hoyde._wcs import URL, USER_AGENT

KOMMUNER = (
    "https://nedlasting.geonorge.no/geonorge/Basisdata/Kommuner/GeoJSON/"
    "Basisdata_0000_Norge_25833_Kommuner_GeoJSON.zip"
)
KOMMUNER_EPSG = 25833

# Grow the territory by this much, so that a patch that only just touches it after
# reprojection is still kept.
GROW_M = 100.0

# Before reprojecting, no edge is longer than this, so that a long straight boundary at sea
# bends with the projection instead of cutting the corner.
MAX_EDGE_M = 1000.0

OUT = Path(__file__).resolve().parent.parent / "src" / "hoyde"
GML = "{http://www.opengis.net/gml}"


def main() -> None:
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=600) as client:
        territory = load_territory(client)
        for zone, epsg in EPSG.items():
            names = patches_touching(territory, zone, coverage(client, epsg))
            path = OUT / f"norway_{epsg}.txt"
            path.write_text("".join(f"{name}\n" for name in names), encoding="ascii")
            print(f"zone {zone}: {len(names)} patches -> {path.relative_to(OUT.parent.parent)}")


def load_territory(client: httpx.Client) -> BaseGeometry:
    """All kommuner merged into one shape, in EPSG:25833, grown by GROW_M."""
    with tempfile.TemporaryDirectory() as tmp:
        zip_path = Path(tmp) / "kommuner.zip"
        print(f"downloading {KOMMUNER}")
        with client.stream("GET", KOMMUNER) as response:
            response.raise_for_status()
            with zip_path.open("wb") as f:
                for chunk in response.iter_bytes():
                    f.write(chunk)
        with zipfile.ZipFile(zip_path) as z:
            (name,) = (n for n in z.namelist() if n.endswith(".geojson"))
            collection = json.loads(z.read(name))
    crs = collection["crs"]["properties"]["name"]
    if crs != f"EPSG:{KOMMUNER_EPSG}":
        raise SystemExit(f"expected the kommuner in EPSG:{KOMMUNER_EPSG}, got {crs}")
    kommuner = [
        shapely.geometry.shape(feature["geometry"])
        for feature in collection["features"]
        if feature["properties"].get("objtype") == "Kommune"
    ]
    print(f"merging {len(kommuner)} kommuner")
    return shapely.union_all(kommuner).buffer(GROW_M)


def coverage(client: httpx.Client, epsg: int) -> BaseGeometry:
    """The area the zone's service covers, from its DescribeCoverage, in the zone's coordinates."""
    response = client.get(
        URL.format(epsg=epsg),
        params={
            "service": "WCS",
            "version": "1.0.0",
            "request": "DescribeCoverage",
            "coverage": f"nhm_dtm_topo_{epsg}",
        },
    )
    response.raise_for_status()
    root = ET.fromstring(response.content)
    for envelope in root.iter(f"{GML}Envelope"):
        if envelope.get("srsName") == f"EPSG:{epsg}":
            (xmin, ymin), (xmax, ymax) = (
                map(float, pos.text.split()) for pos in envelope.iter(f"{GML}pos") if pos.text
            )
            return shapely.box(xmin, ymin, xmax, ymax)
    raise SystemExit(f"no EPSG:{epsg} envelope in the DescribeCoverage of {epsg}")


def patches_touching(territory: BaseGeometry, zone: int, covered: BaseGeometry) -> list[str]:
    """The names of the zone's patches whose square intersects the territory, sorted."""
    epsg = EPSG[zone]
    if epsg != KOMMUNER_EPSG:
        transformer = pyproj.Transformer.from_crs(KOMMUNER_EPSG, epsg, always_xy=True)
        territory = shapely.transform(
            shapely.segmentize(territory, MAX_EDGE_M), transformer.transform, interleaved=False
        )
    land = shapely.intersection(territory, covered)
    if land.is_empty:
        return []
    xmin, ymin, xmax, ymax = land.bounds
    xs = np.arange(np.floor(xmin / PATCH_M), np.ceil(xmax / PATCH_M), dtype=np.int64) * PATCH_M
    ys = np.arange(np.floor(ymin / PATCH_M), np.ceil(ymax / PATCH_M), dtype=np.int64) * PATCH_M
    corners = [(int(x), int(y)) for x in xs for y in ys]
    squares = shapely.box(*np.array([(x, y, x + PATCH_M, y + PATCH_M) for x, y in corners]).T)
    shapely.prepare(land)
    touching = shapely.intersects(land, squares)
    return sorted(Patch(zone, x, y).name for (x, y), t in zip(corners, touching, strict=True) if t)


if __name__ == "__main__":
    main()
