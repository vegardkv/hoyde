# hoyde

`hoyde` gives the heights of the ground in mainland Norway on a fixed 10 m grid, for any bbox.
The heights come from Kartverket's national height model (Nasjonal høydemodell), as a terrain
model: the ground, without trees or buildings. What it downloads it keeps in a cache on disk,
so the next call nearby downloads nothing, and it never asks for ground outside Norway.

## Installing

```sh
uv add hoyde
```

It needs Python 3.12 or newer, and depends only on numpy, httpx and tifffile.

## An example

```python
from pathlib import Path

from hoyde import heights

# Around Galdhøpiggen, in metres in ETRS89 / UTM zone 33 (EPSG:25833).
h = heights(143_000, 6_849_000, 149_000, 6_855_000, cache_path=Path("cache"))

h.values.shape  # (600, 600): rows from north to south, columns from west to east
h.values.max()  # 2468.5, in metres above sea level
h.xmin, h.ymax  # (143000.0, 6855000.0): the north-west corner of the first cell
```

## Filling a cache in advance

There is no prefetch function: call `heights()` in a loop over the area you want.

```python
from pathlib import Path

from hoyde import heights

cache = Path("/var/lib/hoyde")
# Southern Norway in zone 33, one 10 km square at a time. A square outside Norway
# costs no request, and a square already in the cache costs nothing.
for x in range(-100_000, 400_000, 10_000):
    for y in range(6_440_000, 7_000_000, 10_000):
        heights(x, y, x + 10_000, y + 10_000, cache_path=cache)
```

All of mainland Norway in zone 33 is about 5000 squares: a few hours and about 21 GB to
download, and about 3 GB in the cache.

## What a call returns

`heights(xmin, ymin, xmax, ymax, *, utmzone=33, cache_path=None, max_age=None)` returns a
`Heights` with `values`, the bounds `xmin`, `ymin`, `xmax`, `ymax`, and `utmzone`.

- **Coordinates** are metres in ETRS89 / UTM, zone 32, 33 or 35 (EPSG:25832, 25833, 25835).
  Kartverket runs a service for each, so nothing is reprojected. Zone 33 covers all of mainland
  Norway; zone 32 only the south (to 65.8°N) and zone 35 only Troms and Finnmark (from
  68.3°N).
- **The grid is fixed**: cells are 10 m (`hoyde.RESOLUTION_M`), with edges on multiples of
  10 m. The bbox is rounded outward to whole cells, and the rounded bounds are returned with the
  values. The same bbox always gives the same cells, and two overlapping bboxes agree where
  they overlap.
- **Values** are float32 metres above sea level, in an array of (rows, cols): row 0 is north,
  column 0 west. They are rounded to the nearest 5 cm, the precision the cache stores; a call
  without a cache rounds them the same way.
- **The sea is 0.0, and so is every cell outside Norway.** That is what Kartverket's service
  answers there; hoyde fills squares outside Norway with 0.0 without asking. Small negative
  heights at the coast are real answers. Holes in the model on land are 0.0 too. To tell the
  sea from Sweden, use another source, such as Kartverket's kommuner.
- **NaN marks nodata**, if the service ever declares any. No answer seen so far has.
- A cell is one sample of Kartverket's 1 m model (nearest neighbour), not an average.

## The cache

hoyde downloads whole 10 km squares, and with a `cache_path` it keeps each one there
(`<cache_path>/v1/<epsg>/<x km>_<y km>.zlib`, about 0.4 to 0.9 MB each). The cache can be
shared by any number of processes.

- With `cache_path=None`, nothing is kept: every call downloads the squares it needs.
- With a `cache_path`, a square on disk is used and never downloaded again. So a bbox always
  gives the same values from the same cache, but squares downloaded years apart may come from
  different surveys, and where two meet the edge can show.
- With `max_age` as well, a square older than that is downloaded again. If that download
  fails, the old square is used and a warning is logged on the `hoyde` logger: a map drawn from
  old heights is better than no map.
- `v1` is the format of the cache. If a later version changes it, the new version starts an
  empty directory beside the old one; delete the old one by hand.

Each request to the service is logged as one `DEBUG` record on the `hoyde` logger.

## Errors

- `ValueError` for an invalid argument: a zone other than 32, 33 or 35, a bbox that is empty
  or not finite, a `max_age` that is not positive, or a `max_age` without a `cache_path`.
- `hoyde.ServiceError` when a square that is needed is neither in the cache nor downloadable:
  the service cannot be reached, or its answer fails a check. There are no retries; the caller
  decides what to do. Nothing is ever filled in to hide a failure.
- `OSError` when a square cannot be written to the cache.

## Licence

hoyde is MIT licensed.

The heights are Kartverket's, under CC BY 4.0, and must be credited: "© Kartverket". So must
the lists of squares that touch Norway, which ship with hoyde and are made from Kartverket's
kommuner (`tools/build_norway.py`).
