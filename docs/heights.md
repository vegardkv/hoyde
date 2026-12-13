# The heights

What the values from `heights()` mean. Where they come from: [Kartverket's service](service.md).

## Coordinates

Metres in ETRS89 / UTM zone 33 (EPSG:25833). hoyde uses zone 33 only, since
[it is the one zone with all of mainland Norway](service.md#where-each-zone-has-data). To work in
zone 32 or 35, reproject the heights.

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

Across the border, a bbox can show foreign heights up to the edge of a patch, and 0.0 beyond it:
[the service has heights there](service.md#other-countries), but hoyde downloads only the
patches that touch Norway ([Patches](cache.md#patches)).

The heights alone cannot tell these apart. To tell the sea from land, or Norway from Sweden, you
need another dataset, such as Kartverket's kommune boundaries.

The sea is not exactly 0.0 everywhere: it has small noise on either side. Small negative heights
at the coast are real (down to -0.4 m at Hvaler).

## NaN

NaN marks nodata, if the service declares any. It has not been seen so far.
