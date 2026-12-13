# Kartverket's service

What is known about the service hoyde downloads heights from, and how it was found out.
Measured in December 2026 unless it says otherwise. A patch is named by its south-west corner
in km, as in the cache ([On disk](cache.md#on-disk)), and is in zone 33 unless its name starts
with another EPSG code.

## The service

Kartverket serves its national height model (Nasjonal høydemodell) through one WCS per UTM
zone, `https://wcs.geonorge.no/skwms1/wcs.hoyde-dtm-nhm-<epsg>` for 25832, 25833 and 25835, each
with the coverage `nhm_dtm_topo_<epsg>`. It is the terrain model: the ground, without trees or
buildings. A surface model, which includes them, is at `wcs.hoyde-dom-nhm-<epsg>`; hoyde does
not use it.

The model's own grid is 1 m, with cell edges on whole metres.

## Where each zone has data

Outside its data a zone answers 0.0, as for the sea ([0.0](heights.md#00)). DescribeCoverage
gives only a rectangle around the data, and for zones 32 and 35 the rectangle reaches well
beyond it. Each zone was mapped with one request at 1 km cells, compared with zone 33 and
Kartverket's kommune boundaries, and checked with 10 m patches:

- **Zone 33** has all of mainland Norway, not Svalbard. DescribeCoverage: x -100 275 to
  1 150 255, y 6 399 725 to 8 000 275.
- **Zone 32** has Norway up to about 65.3°N. Its data ends on land at about y 7 243 060 at x
  700 to 740 km, and a little further south west of x 680 km. DescribeCoverage reaches
  y 7 300 250 (65.8°N), but southern Nordland inside it is 0.0: 25832/690_7290, the valley
  south of Mosjøen, is 0.0 throughout. At 1 km, some outer islands off Trøndelag and Møre are
  missing too.
- **Zone 35** has Finnmark, not Troms: 99% of Finnmark's land and 12% of Troms'. The western
  edge of its data wanders between x 279 500 and 317 500. Tromsø and Lyngen are inside
  DescribeCoverage, but 0.0.

So zones 32 and 35 answer 0.0 for land they lack, and nothing tells that from the sea. Where
their data ends is not published, and the edges are too irregular to mask, so hoyde uses
zone 33 only.

## Other countries

Zone 33's data reaches across the borders in blocks. In Sweden (350_6940 and 360_6940) and
Russia (1070_7750 and 1080_7750) it has heights throughout, checked at 10 m. At 1 km, 771
patches that do not touch Norway have data, about 61 000 km².

## Resampling

The service resamples to any grid it is asked for: nearest neighbour (the default), bilinear or
bicubic. It reads the `interpolation` parameter, refuses an unknown method, and answers
`interpolation=nearest neighbor` byte for byte as it answers without it.

hoyde asks for nearest neighbour, so a cell is one sample of the 1 m model
([Values](heights.md#values)). An average would mean downloading the 1 m model, 100 times the
data. Nearest neighbour, and edges on multiples of 10 m, are what keep
[the grid](heights.md#the-grid) fixed; checked with requests shifted by 5 km and by one cell
(160_6640).

## The answer

GetCoverage for GeoTIFF answers uncompressed float32 in 128 x 128 tiles, 4.2 MB for a 10 km
patch at 10 m. `ModelTiepoint` is the north-west corner of the bbox asked for,
`ModelPixelScale` the cell size, and the raster type PixelIsArea. For nodata, see
[NaN](heights.md#nan). The service also offers HDF, JPEG2000 and NetCDF.

The size limit in DescribeCoverage is 3840 x 2160 px. An earlier note put it at 2048 px a side,
and found that the service times out on a large request before it ever refuses it.

How long a download takes: [Patches](cache.md#patches).

## Access

The service is open: no key, no registration. GetCapabilities gives `fees` free and
`accessConstraints` None, and Kartverket's terms of use say nothing about automated use: no
limit on requests, no rule on how a client names itself. The answers carry no rate-limit
headers. The contact is hoydedata@kartverket.no. The data's licence:
[Licence](../README.md#licence).

## Other sources, not used

- **"DTM 10 Terrengmodell"** is a ready-made 10 m export, in UTM 33 only, as zipped GeoTIFFs.
  Geonorge's copy is no longer kept up to date; the current one is an export from
  hoydedata.no, filled in from the 2013 edition where laser data is missing. It is made by a
  different process, so its values need not match the WCS, and mixing it into a cache would
  show seams.
- **hoydedata.no's ArcGIS ImageServer** (`hoydedata.no/arcgis/rest/services/DTM/ImageServer`)
  is unexplored.
- **`elevatr`** on PyPI lists Kartverket's 10 m model among its sources. It is small, and not a
  candidate dependency.
