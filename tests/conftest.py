"""The fake height service, and a guard that keeps every other test off the network."""

import io
from collections.abc import Callable

import httpx
import numpy as np
import pytest
import tifffile
from numpy.typing import NDArray

from hoyde import _wcs

CELL = 10


def known_heights(xmin: int, ymax: int, rows: int, cols: int) -> NDArray[np.float32]:
    """The fake service's heights for a grid: a known function of each cell's south-west corner.

    Whole decimetres, so that a round trip through the cache's encoding is exact, and from
    -500 m to 2500 m, so that slicing a patch in the wrong place shows in every cell.
    """
    xs = xmin + CELL * np.arange(cols, dtype=np.int64)
    ys = ymax - CELL * np.arange(1, rows + 1, dtype=np.int64)
    dm = (xs[np.newaxis, :] // CELL * 7 + ys[:, np.newaxis] // CELL * 13) % 30001 - 5000
    return (dm / 10).astype(np.float32)


def geotiff(
    values: NDArray[np.float32],
    *,
    west: float,
    north: float,
    scale: float = 10.0,
    nodata: str | None = None,
) -> bytes:
    """A GeoTIFF as the service writes one: float32, tiepoint at the north-west corner."""
    tags: list[tuple[int, str, int, object, bool]] = [
        (33550, "d", 3, (scale, scale, 0.0), False),
        (33922, "d", 6, (0.0, 0.0, 0.0, west, north, 0.0), False),
    ]
    if nodata is not None:
        tags.append((42113, "s", 0, nodata, False))
    buffer = io.BytesIO()
    tifffile.imwrite(buffer, values, photometric="minisblack", extratags=tags)
    return buffer.getvalue()


class FakeService:
    """A fake WCS that answers GetCoverage with `known_heights`, and records every request.

    A test changes the answer by replacing `answer`; `good_answer` is the default.
    """

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.answer: Callable[[httpx.Request], httpx.Response] = self.good_answer

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.answer(request)

    @staticmethod
    def bbox(request: httpx.Request) -> tuple[int, int, int, int]:
        xmin, ymin, xmax, ymax = (int(v) for v in request.url.params["bbox"].split(","))
        return xmin, ymin, xmax, ymax

    @staticmethod
    def good_answer(request: httpx.Request) -> httpx.Response:
        xmin, _, _, ymax = FakeService.bbox(request)
        rows, cols = int(request.url.params["height"]), int(request.url.params["width"])
        values = known_heights(xmin, ymax, rows, cols)
        return tiff_response(geotiff(values, west=xmin, north=ymax))

    @property
    def patches(self) -> list[tuple[int, int, int, int]]:
        """The bbox of every request so far, in order."""
        return [self.bbox(r) for r in self.requests]


def tiff_response(content: bytes) -> httpx.Response:
    return httpx.Response(200, headers={"content-type": "image/tiff"}, content=content)


def _refuse(request: httpx.Request) -> httpx.Response:
    raise RuntimeError(f"a test tried to reach the network: {request.url}")


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test runs with a client that refuses to reach the network, unless it asks for
    `service`, the fake, or `real_service` in the live tests."""
    monkeypatch.setattr(_wcs, "_client", _wcs._new_client(httpx.MockTransport(_refuse)))


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> FakeService:
    fake = FakeService()
    monkeypatch.setattr(_wcs, "_client", _wcs._new_client(httpx.MockTransport(fake)))
    return fake
