"""Build src/hoyde/norway.txt: the patches that touch Norway.

    uv run --group tools tools/build_norway.py

The territory is Kartverket's national file of kommuner. The kommune polygons cover all the
land, and at sea they reach the line agreed with a neighbour where there is one, and otherwise
one nautical mile beyond the baseline (the line along the outermost islands and skerries). So
no land is left out; the cost is that a coastal patch with nothing but sea in it is still
downloaded once.

The file is in EPSG:25833, the grid's own coordinates, so every patch whose square intersects
the territory is written as it is. Rerun it when a kommune boundary at sea moves, which is rare.
The list is made from Kartverket's data: CC BY 4.0, © Kartverket.
"""

import json
import tempfile
import zipfile
from pathlib import Path

import httpx
import numpy as np
import shapely
from shapely.geometry.base import BaseGeometry

from hoyde._patch import EPSG, PATCH_M, Patch
from hoyde._wcs import USER_AGENT

KOMMUNER = (
    f"https://nedlasting.geonorge.no/geonorge/Basisdata/Kommuner/GeoJSON/"
    f"Basisdata_0000_Norge_{EPSG}_Kommuner_GeoJSON.zip"
)

# Grow the territory by this much, so that a patch that only just touches it is still kept.
GROW_M = 100.0

OUT = Path(__file__).resolve().parent.parent / "src" / "hoyde" / "norway.txt"


def main() -> None:
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=600) as client:
        territory = load_territory(client)
    names = patches_touching(territory)
    OUT.write_text("".join(f"{name}\n" for name in names), encoding="ascii")
    print(f"{len(names)} patches -> {OUT.relative_to(OUT.parent.parent.parent)}")


def load_territory(client: httpx.Client) -> BaseGeometry:
    """All kommuner merged into one shape, in the grid's coordinates, grown by GROW_M."""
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
    if crs != f"EPSG:{EPSG}":
        raise SystemExit(f"expected the kommuner in EPSG:{EPSG}, got {crs}")
    kommuner = [
        shapely.geometry.shape(feature["geometry"])
        for feature in collection["features"]
        if feature["properties"].get("objtype") == "Kommune"
    ]
    print(f"merging {len(kommuner)} kommuner")
    return shapely.union_all(kommuner).buffer(GROW_M)


def patches_touching(territory: BaseGeometry) -> list[str]:
    """The names of the patches whose square intersects the territory, sorted."""
    xmin, ymin, xmax, ymax = territory.bounds
    xs = np.arange(np.floor(xmin / PATCH_M), np.ceil(xmax / PATCH_M), dtype=np.int64) * PATCH_M
    ys = np.arange(np.floor(ymin / PATCH_M), np.ceil(ymax / PATCH_M), dtype=np.int64) * PATCH_M
    corners = [(int(x), int(y)) for x in xs for y in ys]
    squares = shapely.box(*np.array([(x, y, x + PATCH_M, y + PATCH_M) for x, y in corners]).T)
    shapely.prepare(territory)
    touching = shapely.intersects(territory, squares)
    return sorted(Patch(x, y).name for (x, y), t in zip(corners, touching, strict=True) if t)


if __name__ == "__main__":
    main()
