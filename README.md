# hoyde

hoyde has one purpose: easy download of Norwegian height data, with compact caching.

Ground heights for mainland Norway on a fixed 10 m grid, from Kartverket's national height
model (Nasjonal høydemodell). Terrain only: no trees or buildings.

## Install

```sh
uv add hoyde
```

Python 3.12+. Depends only on numpy, httpx and tifffile.

## Usage

```python
from pathlib import Path

from hoyde import heights

# Around Galdhøpiggen, ETRS89 / UTM zone 33 (EPSG:25833)
h = heights(143_000, 6_849_000, 149_000, 6_855_000, cache_path=Path("cache"))

h.values.shape  # (600, 600): row 0 is north, column 0 is west
h.values.max()  # 2468.5 m above sea level
h.xmin, h.ymax  # (143000.0, 6855000.0): north-west corner
```

`heights(xmin, ymin, xmax, ymax, *, utmzone=33, cache_path=None, max_age=None)` returns a
`Heights` with `values` and the bounds `xmin`, `ymin`, `xmax`, `ymax`, `utmzone`.

- **Coordinates:** metres in ETRS89 / UTM zone 32, 33 or 35 (EPSG:25832, 25833, 25835). Zone 33
  covers all of mainland Norway.
- **Grid:** fixed, with 10 m cells (`hoyde.RESOLUTION_M`). The bbox is rounded outward to whole
  cells, and the rounded bounds are returned.
- **Values:** float32 metres above sea level, rounded to 0.1 m. The sea, everything outside
  Norway, and holes in the model are 0.0. NaN is nodata.

More on what the values mean: [docs/heights.md](https://github.com/vegardkv/hoyde/blob/main/docs/heights.md).

## Cache

Heights are downloaded in 10 km patches.

- `cache_path=None`: nothing is kept; every call downloads what it needs.
- `cache_path`: patches are kept there and never downloaded again. Can be shared between
  processes.
- `max_age` (needs `cache_path`): patches older than this are downloaded again. If that fails,
  the old patch is used and a warning is logged.

More on the cache, and how to fill one in advance: [docs/cache.md](https://github.com/vegardkv/hoyde/blob/main/docs/cache.md).

## Errors

- `ValueError`: invalid argument (zone not 32, 33 or 35; empty or non-finite bbox; non-positive
  `max_age`; `max_age` without `cache_path`).
- `hoyde.ServiceError`: a needed patch is not cached and cannot be downloaded. No retries.
- `OSError`: a patch cannot be written to the cache.

## Licence

hoyde is MIT licensed.

The heights, and the list of patches covering Norway that ships with hoyde, are Kartverket's
data under CC BY 4.0. Credit "© Kartverket".
