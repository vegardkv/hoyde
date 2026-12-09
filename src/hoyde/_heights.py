"""heights(): round the bbox out to the grid, fill the patches it touches, and stitch them."""

import logging
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from hoyde._norway import in_norway
from hoyde._patch import EPSG, PATCH_CELLS, RESOLUTION_M, Patch, patches
from hoyde._store import DirectoryStore, Store
from hoyde._wcs import ServiceError, fetch

logger = logging.getLogger("hoyde")

_CELL_M = int(RESOLUTION_M)


@dataclass(frozen=True)
class Heights:
    """Heights on the grid, and the bbox they cover."""

    values: NDArray[np.float32]
    """(rows, cols) metres above sea level; row 0 is north, column 0 west. NaN is nodata."""
    xmin: float
    """The bbox asked for, rounded out to the grid: the outer edges of the outer cells."""
    ymin: float
    xmax: float
    ymax: float
    utmzone: int


def heights(  # noqa: PLR0913 - the bbox as four numbers is a deliberate choice of the API
    xmin: float,
    ymin: float,
    xmax: float,
    ymax: float,
    *,
    utmzone: int = 33,
    cache_path: Path | None = None,
    max_age: timedelta | None = None,
) -> Heights:
    """The heights of the ground in a bbox, on the fixed 10 m grid.

    The bbox is metres in ETRS89 / UTM zone `utmzone` (32, 33 or 35), and is rounded outward
    to whole 10 m cells. The sea, and every cell outside Norway, is 0.0.

    With a `cache_path`, every patch downloaded is kept there and never downloaded again,
    unless it is older than `max_age`. Then it is downloaded again, and if that fails the old
    patch is used and a warning logged. Without a `cache_path`, nothing is kept.

    Raises ValueError for an invalid argument, and ServiceError if a patch that is needed
    cannot be downloaded.
    """
    if utmzone not in EPSG:
        raise ValueError(f"utmzone must be one of {sorted(EPSG)}, not {utmzone!r}")
    if not all(math.isfinite(v) for v in (xmin, ymin, xmax, ymax)):
        raise ValueError(f"the bbox must be finite: {(xmin, ymin, xmax, ymax)}")
    if xmin >= xmax or ymin >= ymax:
        raise ValueError(f"the bbox needs xmin < xmax and ymin < ymax: {(xmin, ymin, xmax, ymax)}")
    if max_age is not None:
        if cache_path is None:
            raise ValueError("max_age means nothing without a cache_path")
        if max_age <= timedelta(0):
            raise ValueError(f"max_age must be positive, not {max_age}")

    x0 = math.floor(xmin / RESOLUTION_M) * _CELL_M
    y0 = math.floor(ymin / RESOLUTION_M) * _CELL_M
    x1 = math.ceil(xmax / RESOLUTION_M) * _CELL_M
    y1 = math.ceil(ymax / RESOLUTION_M) * _CELL_M
    store = None if cache_path is None else DirectoryStore(cache_path)

    values = np.empty(((y1 - y0) // _CELL_M, (x1 - x0) // _CELL_M), np.float32)
    for patch in patches(utmzone, x0, y0, x1, y1):
        patch_values = _fill(patch, store, max_age)
        # Copy the part of the patch inside the bbox. Both are on the same grid, and rows run
        # from the north, so this is slicing.
        px0, py0, px1, py1 = patch.bounds
        ix0, iy0, ix1, iy1 = max(x0, px0), max(y0, py0), min(x1, px1), min(y1, py1)
        rows = slice((y1 - iy1) // _CELL_M, (y1 - iy0) // _CELL_M)
        cols = slice((ix0 - x0) // _CELL_M, (ix1 - x0) // _CELL_M)
        patch_rows = slice((py1 - iy1) // _CELL_M, (py1 - iy0) // _CELL_M)
        patch_cols = slice((ix0 - px0) // _CELL_M, (ix1 - px0) // _CELL_M)
        values[rows, cols] = patch_values[patch_rows, patch_cols]
    return Heights(values, float(x0), float(y0), float(x1), float(y1), utmzone)


def _fill(patch: Patch, store: Store | None, max_age: timedelta | None) -> NDArray[np.float32]:
    """A patch's heights: zeros outside Norway, else from the store or the service."""
    if not in_norway(patch):
        return np.zeros((PATCH_CELLS, PATCH_CELLS), np.float32)
    if store is None:
        return fetch(patch)
    stored = store.read(patch)
    if stored is None:
        values = fetch(patch)
        store.write(patch, values)
        return values
    if max_age is None or datetime.now(UTC) - stored.written <= max_age:
        return stored.values
    try:
        values = fetch(patch)
    except ServiceError as e:
        # A map drawn from old heights is better than no map.
        logger.warning(
            "using patch %s written %s, older than max_age, since downloading it again failed: %s",
            patch,
            stored.written.isoformat(timespec="seconds"),
            e,
        )
        return stored.values
    store.write(patch, values)
    return values
