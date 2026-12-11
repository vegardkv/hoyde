# The heights

What the values from `heights()` mean.

## Source

Kartverket's national height model (Nasjonal høydemodell), as a terrain model: the ground,
without trees or buildings. Kartverket serves it on a 1 m grid; hoyde asks for 10 m.

## Zones

Kartverket runs one service per zone. hoyde asks the one for the zone you pass, so nothing is
reprojected.

| `utmzone` | EPSG  | Covers                                 |
| --------- | ----- | -------------------------------------- |
| 32        | 25832 | Southern Norway, up to 65.8°N          |
| 33        | 25833 | All of mainland Norway, not Svalbard   |
| 35        | 25835 | Troms and Finnmark, from 68.3°N        |

Outside what a zone covers, the heights are 0.0.

## The grid

Cells are 10 m, with edges on multiples of 10 m in the zone's coordinates. The bbox is rounded
outward to whole cells, and the returned bounds are the rounded ones.

The grid is fixed. The same bbox always gives the same cells, and overlapping bboxes agree cell
for cell where they overlap.

## Values

- **Metres above sea level**, as float32, rounded to the nearest 0.1 m. The rounding is the
  same with or without a cache.
- **One sample per cell.** Each cell is the 1 m model's value at that point (nearest
  neighbour), not an average of the 10 x 10 m under it. A cell need not land on a summit:
  Galdhøpiggen (2469 m) is 2468.5 m at its highest in zone 33, and 2467.6 m in zone 32.
- **Rows run north to south**, columns west to east. `values[0, 0]` is the north-west cell.

## 0.0

0.0 is:

- the sea,
- everything outside Norway, and outside the zone's coverage,
- holes in the model on land.

The heights alone cannot tell these apart. To tell the sea from land, or Norway from Sweden, you
need another dataset, such as Kartverket's kommune boundaries.

The sea is not exactly 0.0 everywhere: it has small noise on either side. Small negative heights
at the coast are real (down to -0.4 m at Hvaler).

## NaN

NaN marks nodata, if the service declares any. It has not been seen so far.
