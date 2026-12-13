# The heights

What the values from `heights()` mean.

## Source

Kartverket's national height model (Nasjonal høydemodell), as a terrain model: the ground,
without trees or buildings. Kartverket serves it on a 1 m grid; hoyde asks for 10 m.

## Coordinates

Metres in ETRS89 / UTM zone 33 (EPSG:25833), for all of mainland Norway, not Svalbard.

Kartverket also serves the model in zones 32 and 35, but each has data for only part of
Norway: zone 32 stops at about 65.3°N, and zone 35 has Finnmark but not Troms. Elsewhere they
answer 0.0, as if the land were sea. hoyde uses zone 33 only. To work in zone 32 or 35,
reproject the heights.

## The grid

Cells are 10 m, with edges on multiples of 10 m. The bbox is rounded outward to whole cells, and
the returned bounds are the rounded ones.

The grid is fixed. The same bbox always gives the same cells, and overlapping bboxes agree cell
for cell where they overlap.

## Values

- **Metres above sea level**, as float32, rounded to the nearest 0.1 m. The rounding is the
  same with or without a cache.
- **One sample per cell.** Each cell is the 1 m model's value at that point (nearest
  neighbour), not an average of the 10 x 10 m under it. A cell need not land on a summit:
  Galdhøpiggen (2469 m) is 2468.5 m at its highest.
- **Rows run north to south**, columns west to east. `values[0, 0]` is the north-west cell.

## 0.0

0.0 is:

- the sea,
- holes in the model on land,
- outside Norway, except along the border.

Kartverket has heights for parts of the neighbouring countries. hoyde downloads only the 10 km
patches that touch Norway ([Patches](cache.md#patches)), so across the border a bbox can show
foreign heights up to the edge of a patch, and 0.0 beyond it.

The heights alone cannot tell these apart. To tell the sea from land, or Norway from Sweden, you
need another dataset, such as Kartverket's kommune boundaries.

The sea is not exactly 0.0 everywhere: it has small noise on either side. Small negative heights
at the coast are real (down to -0.4 m at Hvaler).

## NaN

NaN marks nodata, if the service declares any. It has not been seen so far.
