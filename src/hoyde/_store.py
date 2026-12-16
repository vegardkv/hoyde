"""The cache of patches on disk, and how a patch is encoded there.

All reading and writing of patches goes through `Store`, so that the cache can be replaced
without touching anything else. The store takes and returns heights in metres; how it encodes
them is its own business. `DirectoryStore` is the one implementation.

Layout: `<cache_path>/v1/160_6640.zlib`. `v1` is the format version. It covers the
encoding, the patch size, the grid and the source together: if any of them changes, the version
goes up and the new version starts with an empty directory. Old versions are never read or
migrated; they are deleted by hand.

Encoding. Only the first step loses anything (at most 5 cm); every step after it is exactly
reversible:

1. Metres become int16 decimetres, `round(h * 10)`. The range of ±3276.7 m holds all of Norway
   (0 to 2469 m) with plenty to spare. NaN becomes -32768.
2. Each row is stored as the difference from the cell before it, in int16. Where a difference
   overflows it wraps around, and the cumulative sum on decoding wraps back, so this step is
   exact whatever the values.
3. The bytes are reordered: all high bytes first, then all low bytes. Neighbouring heights
   differ little, so the high bytes are long runs that compress well.
4. zlib at level 6.

The file holds those bytes and nothing else; its shape is the patch size, which the format
version fixes.

Measured in December 2026 (float32 as served is 4.0 MB a patch, int16 decimetres 2.0 MB):

    patch                  heights          int16 + zlib   this encoding
    160_6640 mountain      190 to 1028 m    1.36 MB        0.88 MB
    410_7530 Lofoten       -0.2 to 1023 m   1.05 MB        0.69 MB
    -50_6540 Jæren         -0.3 to 68 m     0.67 MB        0.50 MB
    260_6550 Hvaler        -0.4 to 73 m     0.53 MB        0.41 MB

Decoding takes 15 to 20 ms, nothing next to the second or two a download takes. float16 would
be the same size as int16, but its error grows to 0.5 m above 1024 m and 1 m above 2048 m. A
patch of nothing but sea compresses to a few KB, so it needs no special handling.

Writes are atomic: a patch is written to `.partial-<random>` in the same directory and moved
into place with `Path.replace` (`os.replace`), so a patch on disk is either whole or absent. A
killed process leaves only a `.partial-*` file, which nothing reads. Two processes fetching the
same patch both download it and the last rename wins; both wrote the same bytes.

A patch damaged some other way, by a disk fault or a bad copy, reads as missing, with a warning,
so it is downloaded again and replaced. It is not deleted on reading: another process may have
replaced it with a whole one by then.
"""

import logging
import os
import tempfile
import zlib
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

from hoyde._patch import PATCH_CELLS, Patch

logger = logging.getLogger("hoyde")

FORMAT_VERSION = "v1"

_DM_PER_M = 10
_NODATA_DM = np.iinfo(np.int16).min  # -32768
_MAX_DM = np.iinfo(np.int16).max  # 32767, and -32767 is the lowest height
_ZLIB_LEVEL = 6
_SHAPE = (PATCH_CELLS, PATCH_CELLS)


@dataclass(frozen=True)
class Stored:
    """A patch read from a store, and when it was written there."""

    values: NDArray[np.float32]
    written: datetime


class Store(Protocol):
    def read(self, patch: Patch) -> Stored | None:
        """The patch, or None if the store has no usable copy of it."""
        ...

    def write(self, patch: Patch, values: NDArray[np.float32]) -> None: ...


class DirectoryStore:
    """Patches as files in a directory; see the module's docstring."""

    def __init__(self, cache_path: Path) -> None:
        self._root = Path(cache_path) / FORMAT_VERSION

    def path(self, patch: Patch) -> Path:
        return self._root / f"{patch.name}.zlib"

    def read(self, patch: Patch) -> Stored | None:
        path = self.path(patch)
        # One open, one read: on Windows, os.replace fails while another process has the file
        # open, so the window is kept small. The time written is the file's modification time.
        try:
            with path.open("rb") as f:
                mtime = os.fstat(f.fileno()).st_mtime
                data = f.read()
        except FileNotFoundError:
            return None
        try:
            values = decode(data)
        except (zlib.error, ValueError) as e:
            logger.warning("cached patch %s is damaged; downloading it again: %s", path, e)
            return None
        return Stored(values, datetime.fromtimestamp(mtime, UTC))

    def write(self, patch: Patch, values: NDArray[np.float32]) -> None:
        path = self.path(patch)
        data = encode(values)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".partial-", dir=path.parent)
        partial = Path(name)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            try:
                partial.replace(path)  # os.replace: atomic, and it overwrites an existing patch
            except OSError as e:
                if not path.exists():
                    raise
                # On Windows os.replace fails while another process has the patch open. The
                # patch on disk is still whole, and the caller has the values just downloaded.
                logger.warning("could not replace the cached patch %s: %s", path, e)
        finally:
            partial.unlink(missing_ok=True)


def to_decimetres(values: NDArray[np.floating]) -> NDArray[np.int16]:
    """Metres to int16 decimetres, rounded to the nearest; NaN becomes -32768.

    A value outside ±3276.7 m is a ValueError, never wrapped or clipped.
    """
    dm = np.round(values.astype(np.float64) * _DM_PER_M)
    out_of_range = np.abs(dm) > _MAX_DM  # False for NaN
    if out_of_range.any():
        worst = values[out_of_range][np.argmax(np.abs(dm[out_of_range]))]
        raise ValueError(f"height {worst} m is outside the range ±{_MAX_DM / _DM_PER_M} m")
    return np.where(np.isnan(dm), _NODATA_DM, dm).astype(np.int16)


def from_decimetres(dm: NDArray[np.int16]) -> NDArray[np.float32]:
    """int16 decimetres to float32 metres; -32768 becomes NaN."""
    values = dm.astype(np.float32) / np.float32(_DM_PER_M)
    values[dm == _NODATA_DM] = np.nan
    return values


def encode(values: NDArray[np.float32]) -> bytes:
    """A patch's heights in metres, as the bytes of its file."""
    if values.shape != _SHAPE:
        raise ValueError(f"a patch is {_SHAPE}, not {values.shape}")
    dm = to_decimetres(values)
    diffs = np.diff(dm, axis=1, prepend=np.int16(0))  # int16 throughout, so it wraps
    planes = diffs.astype(">i2").view(np.uint8).reshape(-1, 2).T  # high bytes, then low
    return zlib.compress(planes.tobytes(), _ZLIB_LEVEL)


def decode(data: bytes) -> NDArray[np.float32]:
    """The bytes of a patch's file, as its heights in metres."""
    raw = zlib.decompress(data)
    expected = 2 * _SHAPE[0] * _SHAPE[1]
    if len(raw) != expected:
        raise ValueError(f"a patch decodes to {expected} bytes, not {len(raw)}")
    planes = np.frombuffer(raw, np.uint8).reshape(2, -1)
    diffs = planes.T.copy().view(">i2").reshape(_SHAPE)
    dm = np.cumsum(diffs, axis=1, dtype=np.int16)
    return from_decimetres(dm)
