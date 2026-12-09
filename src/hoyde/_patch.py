"""The fixed grid, and the 10 km patches it is downloaded and cached in.

Cells are `RESOLUTION_M` on a side, with edges on multiples of it. Patches are `PATCH_CELLS`
cells on a side, with edges on multiples of `PATCH_M` in the zone's coordinates. The grid is
fixed so that patches fetched at different times, for different callers, line up exactly:
stitching them together is slicing, with no resampling.

At 10 km a patch is one request to the service (its limit is well above 1000 px a side), about
4 MB as float32 in memory and about 1 MB in the cache. A small bbox still costs whole patches,
but the next call nearby finds them in the cache.
"""

from dataclasses import dataclass

RESOLUTION_M = 10.0
"""The side of a grid cell, in metres. Cell edges lie on multiples of it."""

PATCH_CELLS = 1000
"""The side of a patch, in cells."""

PATCH_M = PATCH_CELLS * int(RESOLUTION_M)
"""The side of a patch, in metres: 10 km."""

EPSG = {32: 25832, 33: 25833, 35: 25835}
"""The zones Kartverket runs a height service for, and their EPSG codes (ETRS89 / UTM)."""


@dataclass(frozen=True)
class Patch:
    """A 10 km patch of the grid: a zone, and the south-west corner in metres."""

    zone: int
    x: int
    y: int

    @property
    def epsg(self) -> int:
        return EPSG[self.zone]

    @property
    def name(self) -> str:
        """The south-west corner in kilometres, such as `160_6640` or `-110_6390`."""
        return f"{self.x // 1000}_{self.y // 1000}"

    @property
    def bounds(self) -> tuple[int, int, int, int]:
        """xmin, ymin, xmax, ymax in metres."""
        return self.x, self.y, self.x + PATCH_M, self.y + PATCH_M

    def __str__(self) -> str:
        return f"{self.epsg}/{self.name}"


def patches(zone: int, xmin: int, ymin: int, xmax: int, ymax: int) -> list[Patch]:
    """The patches a bbox overlaps, north to south and west to east.

    The bbox is in whole metres. A patch that only touches its edge is not included. The order
    is fixed so that downloads, and the log records of them, are reproducible.
    """
    columns = range(xmin // PATCH_M, -(-xmax // PATCH_M))
    rows = range(-(-ymax // PATCH_M) - 1, ymin // PATCH_M - 1, -1)
    return [Patch(zone, i * PATCH_M, j * PATCH_M) for j in rows for i in columns]
