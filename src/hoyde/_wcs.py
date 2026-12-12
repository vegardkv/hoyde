"""Kartverket's height service: the request for a patch, and the checks on the answer.

What is known about the service (the next person to touch it should read this first):

- **The service.** It serves Kartverket's national height model (Nasjonal høydemodell, NHM)
  as a terrain model: the ground, without trees or buildings. There is one WCS per zone,
  `wcs.hoyde-dtm-nhm-25832`, `-25833` and `-25835`, each with the coverage
  `nhm_dtm_topo_<epsg>`. A surface model, which does include trees and buildings, is at
  `wcs.hoyde-dom-nhm-<epsg>`; it is not used.
- **Its own grid is 1 m**, with cell edges on whole metres. What each zone covers
  (DescribeCoverage, December 2026):

  - 25832: x 249 750 to 780 750, y 6 399 750 to 7 300 250; 3.5°E to 15.1°E, 57.7°N to 65.8°N.
    Southern Norway only.
  - 25833: x -100 275 to 1 150 255, y 6 399 725 to 8 000 275; 2°W to 33.3°E, 57.3°N to 72.1°N.
    All of mainland Norway, not Svalbard.
  - 25835: x 199 750 to 700 250, y 7 589 995 to 7 950 005; 18.5°E to 32.7°E, 68.3°N to 71.7°N.
    Troms and Finnmark only.

  A request that reaches outside a zone's coverage is still answered, with 0.0 outside it
  (25832/240_6550 and 25835/190_7600, December 2026). The Norway lists hold such patches.

- **It resamples to any grid it is asked for**: nearest neighbour (the default), bilinear or
  bicubic. It reads the `interpolation` parameter (an unknown method is an exception), and an
  answer with `interpolation=nearest neighbor` is byte for byte the answer without it. hoyde
  sends it anyway, so that a change to the default cannot quietly change new patches. With
  nearest neighbour a 10 m cell is one sample of the 1 m model, not an average of the cells
  under it; an average would mean downloading the 1 m model, 100 times the data. The grid is
  fixed only because hoyde always asks with edges on multiples of 10 m. Two overlapping
  requests agree cell for cell where they overlap, whether they are shifted by 5 km or by one
  cell (25833/160_6640, December 2026).
- **The answer** to a GetCoverage for GeoTIFF is uncompressed float32 in 128 x 128 tiles, 4.2 MB
  for a 10 km patch at 10 m. `ModelTiepoint` is the north-west corner of the bbox asked for,
  `ModelPixelScale` the cell size, and the raster type PixelIsArea. No `GDAL_NODATA` tag has
  been seen. The service also offers HDF, JPEG2000 and NetCDF.
- **Speed:** a 10 km patch took 0.5 to 2.4 s (about ten measurements, December 2026).
- **Size limit:** DescribeCoverage gives 3840 x 2160 px. An earlier note put it at 2048 px a
  side, and found that the service times out on a large request before it ever refuses it.
- **Failures** come back as HTTP 200 with an XML ServiceException
  (`application/vnd.ogc.se_xml`), so the content type is checked.
- **The bbox** must be plain numbers: the service rejects scientific notation.
- **The sea and other countries are 0.0, not nodata.** The sea is a flat 0.0 with small noise
  on either side (down to -0.4 m at Hvaler), so small negative heights at the coast are real
  answers, not errors. The model also has holes on land, and those are answered as 0.0 too. A
  map needs another source to tell Sweden from the sea; mapup uses the kommuner.
- **Galdhøpiggen** (2469 m) is 2468.5 m at its highest in zone 33 and 2467.6 m in zone 32: a
  10 m cell is one sample, and need not land on the summit.
- **The whole country:** 5030 patches touch Norway in zone 33, 3017 in zone 32 and 1071 in
  zone 35 (`tools/build_norway.py`, December 2026). At 0.5 to 2.4 s and 4.2 MB a patch, zone 33
  is 1 to 3.5 hours and 21 GB to download, and about 3 GB in the cache. The whole area zone 33's
  service covers is about 20 000 patches; the lists save all but those that touch Norway.
- **Other products, not used:**

  - "DTM 10 Terrengmodell" is a ready-made 10 m export, in UTM 33 only, as zipped GeoTIFFs.
    Geonorge's copy is no longer kept up to date; the current one is an export from
    hoydedata.no, filled in from the 2013 edition where laser data is missing. It is made by a
    different process, so its values need not match the WCS, and mixing it into the cache
    would show seams.
  - hoydedata.no also runs an ArcGIS ImageServer
    (`hoydedata.no/arcgis/rest/services/DTM/ImageServer`). It is unexplored.

- **Access** is open: no key, no registration. GetCapabilities gives `fees` free and
  `accessConstraints` None, and Kartverket's terms of use say nothing about automated use: no
  limit on requests, no rule on how a client names itself (December 2026). The answers carry
  no rate-limit headers. The contact is hoydedata@kartverket.no.
- **Licence:** CC BY 4.0; credit "© Kartverket".
- **Prior art:** `elevatr` on PyPI lists Kartverket's 10 m model among its sources. It is
  small, and not a candidate dependency.
"""

import io
import logging
import math
from importlib.metadata import version

import httpx
import numpy as np
import tifffile
from numpy.typing import NDArray

from hoyde._patch import PATCH_CELLS, RESOLUTION_M, Patch
from hoyde._store import from_decimetres, to_decimetres

logger = logging.getLogger("hoyde")

URL = "https://wcs.geonorge.no/skwms1/wcs.hoyde-dtm-nhm-{epsg}"

# So that the operator can tell who is asking before deciding to block it. It names hoyde, and
# nothing about the program using hoyde or that program's users: the service asks for no
# identification (see Access above), and the users' details would be personal data sent to a
# third party for nothing.
USER_AGENT = f"hoyde/{version('hoyde')} (+https://github.com/vegardkv/hoyde)"

# A patch takes a second or two, but the service has slow days.
TIMEOUT_S = 180.0

_TIFF_MODEL_PIXEL_SCALE = 33550
_TIFF_MODEL_TIEPOINT = 33922
_TIFF_GDAL_NODATA = 42113

# The georeferencing is compared to the patch with this much slack, in metres.
_GEOREF_TOLERANCE_M = 0.01


class ServiceError(Exception):
    """The height service could not be reached, or gave an answer that fails the checks."""


_client: httpx.Client | None = None


def _new_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """A client for the service; the tests pass their fake service as the transport."""
    return httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT_S, transport=transport)


def _get_client() -> httpx.Client:
    """One client per process, made when first needed; it keeps the connection open."""
    global _client
    if _client is None:
        _client = _new_client()
    return _client


def fetch(patch: Patch) -> NDArray[np.float32]:
    """Download one patch: float32 metres, row 0 north, NaN where the service declares nodata.

    The values come back already rounded to the cache's decimetres, so a patch just downloaded
    gives the same values as the same patch read back from a cache. There are no retries: any
    failure is a ServiceError at once, and the caller decides what to do.
    """
    url = URL.format(epsg=patch.epsg)
    xmin, ymin, xmax, ymax = patch.bounds
    params = {
        "service": "WCS",
        "version": "1.0.0",
        "request": "GetCoverage",
        "coverage": f"nhm_dtm_topo_{patch.epsg}",
        "crs": f"EPSG:{patch.epsg}",
        "bbox": f"{xmin:d},{ymin:d},{xmax:d},{ymax:d}",  # never scientific notation
        "width": str(PATCH_CELLS),
        "height": str(PATCH_CELLS),
        "format": "GeoTIFF",
        "interpolation": "nearest neighbor",
    }
    logger.debug("GetCoverage %s from %s", patch, url)  # one record per request; mapup counts them
    try:
        response = _get_client().get(url, params=params)
    except httpx.HTTPError as e:
        raise ServiceError(f"patch {patch}: {e!r}") from e
    values = _read_answer(patch, response)
    try:
        return from_decimetres(to_decimetres(values))
    except ValueError as e:
        raise ServiceError(f"patch {patch}: {e}") from e


def _read_answer(patch: Patch, response: httpx.Response) -> NDArray[np.float32]:
    """The heights in an answer, after checking that it is the patch asked for."""
    if response.status_code != httpx.codes.OK:
        raise ServiceError(f"patch {patch}: HTTP {response.status_code}: {_excerpt(response)}")
    content_type = response.headers.get("content-type", "").split(";")[0].strip()
    if content_type != "image/tiff":
        raise ServiceError(f"patch {patch}: answered {content_type!r}: {_excerpt(response)}")
    try:
        with tifffile.TiffFile(io.BytesIO(response.content)) as tif:
            page = tif.pages.first
            values = page.asarray()
            scale = _tag(page, _TIFF_MODEL_PIXEL_SCALE)
            tiepoint = _tag(page, _TIFF_MODEL_TIEPOINT)
            nodata = _tag(page, _TIFF_GDAL_NODATA)
    # TiffFileError (not a TIFF) is a ValueError only from tifffile 2025.9.20.
    except (tifffile.TiffFileError, ValueError, OSError, IndexError, KeyError) as e:
        raise ServiceError(f"patch {patch}: not a readable GeoTIFF: {e}") from e
    if values.shape != (PATCH_CELLS, PATCH_CELLS):
        raise ServiceError(
            f"patch {patch}: shape {values.shape}, not {PATCH_CELLS} x {PATCH_CELLS} with one band"
        )
    xmin, _, _, ymax = patch.bounds
    if not _starts_with(scale, (RESOLUTION_M, RESOLUTION_M)) or not _starts_with(
        tiepoint, (0, 0, 0, xmin, ymax)
    ):
        raise ServiceError(
            f"patch {patch}: georeferenced with ModelPixelScale {scale} and ModelTiepoint "
            f"{tiepoint}, not {RESOLUTION_M} m from the north-west corner ({xmin}, {ymax})"
        )
    values = values.astype(np.float32)
    if nodata is not None:
        try:
            nodata_value = float(str(nodata).strip("\x00 "))
        except ValueError as e:
            raise ServiceError(f"patch {patch}: GDAL_NODATA {nodata!r} is not a number") from e
        values[values == nodata_value] = np.nan
    return values


def _tag(page: tifffile.TiffPage, code: int) -> object:
    tag = page.tags.get(code)
    return None if tag is None else tag.value


def _starts_with(actual: object, expected: tuple[float, ...]) -> bool:
    """Whether a numeric tag starts with the expected values, within the tolerance."""
    if not isinstance(actual, tuple | list) or len(actual) < len(expected):
        return False
    return all(
        isinstance(a, int | float) and math.isclose(a, e, abs_tol=_GEOREF_TOLERANCE_M)
        for a, e in zip(actual, expected, strict=False)
    )


def _excerpt(response: httpx.Response) -> str:
    """The start of an answer that is not a GeoTIFF, such as the service's XML exception."""
    return " ".join(response.content[:500].decode("utf-8", "replace").split())
