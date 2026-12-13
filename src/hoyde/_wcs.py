"""Kartverket's height service: the request for a patch, and the checks on the answer.

What is known about the service is in docs/service.md: read it before changing this module.
"""

import io
import logging
import math
from importlib.metadata import version

import httpx
import numpy as np
import tifffile
from numpy.typing import NDArray

from hoyde._patch import EPSG, PATCH_CELLS, RESOLUTION_M, Patch
from hoyde._store import from_decimetres, to_decimetres

logger = logging.getLogger("hoyde")

URL = f"https://wcs.geonorge.no/skwms1/wcs.hoyde-dtm-nhm-{EPSG}"

# So that the operator can tell who is asking before deciding to block it. It names hoyde only:
# the service asks for no identification (docs/service.md, Access).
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
    xmin, ymin, xmax, ymax = patch.bounds
    params = {
        "service": "WCS",
        "version": "1.0.0",
        "request": "GetCoverage",
        "coverage": f"nhm_dtm_topo_{EPSG}",
        "crs": f"EPSG:{EPSG}",
        # Plain numbers: the service rejects scientific notation.
        "bbox": f"{xmin:d},{ymin:d},{xmax:d},{ymax:d}",
        "width": str(PATCH_CELLS),
        "height": str(PATCH_CELLS),
        "format": "GeoTIFF",
        # The default, sent anyway, so that a change to the default cannot quietly change new
        # patches.
        "interpolation": "nearest neighbor",
    }
    # One record per request, so that a caller can count downloads.
    logger.debug("GetCoverage %s from %s", patch, URL)
    try:
        response = _get_client().get(URL, params=params)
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
    # The service answers a failure with HTTP 200 and an XML ServiceException
    # (application/vnd.ogc.se_xml), so the content type is what tells.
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
