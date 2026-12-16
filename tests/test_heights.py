import dataclasses
import logging
import math
import os
import time
from datetime import timedelta
from pathlib import Path

import httpx
import numpy as np
import pytest
from conftest import FakeService, geotiff, known_heights, tiff_response

from hoyde import RESOLUTION_M, Heights, ServiceError, heights

# Inland, around Kongsberg: these patches and their neighbours are all in Norway.
X, Y = 160_000, 6_640_000
STOCKHOLM = (674_000, 6_580_000)
DAY = timedelta(days=1)


def _cached_files(cache) -> list[str]:
    return sorted(p.name for p in cache.rglob("*") if p.is_file())


def _age(cache, days: float) -> None:
    """Make every patch in the cache look `days` old."""
    then = time.time() - days * 86_400
    for path in cache.rglob("*.zlib"):
        os.utime(path, (then, then))


def _service_down(request: httpx.Request) -> httpx.Response:
    return httpx.Response(503, content=b"down for maintenance")


def test_the_bbox_is_rounded_out_to_the_grid(service: FakeService) -> None:
    result = heights(X + 3, Y + 7, X + 27, Y + 11)
    assert (result.xmin, result.ymin, result.xmax, result.ymax) == (X, Y, X + 30, Y + 20)
    assert result.values.shape == (2, 3)
    assert result.values.dtype == np.float32
    np.testing.assert_array_equal(result.values, known_heights(X, Y + 20, 2, 3))


def test_a_bbox_on_the_grid_is_kept(service: FakeService) -> None:
    result = heights(X + 10.0, Y - 20.0, X + 50.0, Y + 30.0)
    assert (result.xmin, result.ymin, result.xmax, result.ymax) == (X + 10, Y - 20, X + 50, Y + 30)
    assert result.values.shape == (5, 4)


def test_bounds_are_floats(service: FakeService) -> None:
    result = heights(X, Y, X + 10, Y + 10)
    assert all(type(v) is float for v in (result.xmin, result.ymin, result.xmax, result.ymax))
    assert RESOLUTION_M == 10.0


def test_a_bbox_across_a_patch_corner_stitches_cell_for_cell(service: FakeService) -> None:
    corner_x, corner_y = X + 10_000, Y + 10_000
    result = heights(corner_x - 1234, corner_y - 2345, corner_x + 3456, corner_y + 4567)
    xmin, ymax = corner_x - 1240, corner_y + 4570
    assert (result.xmin, result.ymax) == (xmin, ymax)
    rows, cols = result.values.shape
    assert (rows, cols) == ((4570 + 2350) // 10, (1240 + 3460) // 10)
    np.testing.assert_array_equal(result.values, known_heights(xmin, ymax, rows, cols))
    # One request a patch, north to south and west to east.
    assert service.patches == [
        (X, Y + 10_000, X + 10_000, Y + 20_000),
        (X + 10_000, Y + 10_000, X + 20_000, Y + 20_000),
        (X, Y, X + 10_000, Y + 10_000),
        (X + 10_000, Y, X + 20_000, Y + 10_000),
    ]


def test_heights_is_frozen(service: FakeService) -> None:
    result = heights(X, Y, X + 10, Y + 10)
    assert isinstance(result, Heights)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.xmin = 0.0  # ty: ignore[invalid-assignment]


def test_outside_norway_is_zeros_without_a_request(service: FakeService) -> None:
    x, y = STOCKHOLM
    result = heights(x, y, x + 3000, y + 4000)
    assert result.values.shape == (400, 300)
    assert (result.values == 0.0).all()
    assert service.requests == []


def test_a_cache_hit_makes_no_request(service: FakeService, tmp_path) -> None:
    first = heights(X + 100, Y + 100, X + 900, Y + 900, cache_path=tmp_path)
    assert len(service.requests) == 1
    assert _cached_files(tmp_path) == ["160_6640.zlib"]
    second = heights(X + 100, Y + 100, X + 900, Y + 900, cache_path=tmp_path)
    assert len(service.requests) == 1
    np.testing.assert_array_equal(first.values, second.values)


def test_a_download_gives_the_same_values_as_the_cache(service: FakeService, tmp_path) -> None:
    """The values are rounded to the cache's decimetres even on the call that downloads them."""

    def answer(request: httpx.Request) -> httpx.Response:
        values = known_heights(X, Y + 10_000, 1000, 1000) + np.float32(0.033)
        return tiff_response(geotiff(values, west=X, north=Y + 10_000))

    service.answer = answer
    downloaded = heights(X, Y, X + 500, Y + 500, cache_path=tmp_path)
    cached = heights(X, Y, X + 500, Y + 500, cache_path=tmp_path)
    uncached = heights(X, Y, X + 500, Y + 500)
    np.testing.assert_array_equal(downloaded.values, cached.values)
    np.testing.assert_array_equal(uncached.values, cached.values)
    np.testing.assert_array_equal(cached.values, known_heights(X, Y + 500, 50, 50))


def test_without_a_cache_nothing_is_kept(service: FakeService, tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    heights(X, Y, X + 10, Y + 10)
    heights(X, Y, X + 10, Y + 10)
    assert len(service.requests) == 2
    assert list(tmp_path.iterdir()) == []


def test_a_fresh_patch_is_not_downloaded_again(service: FakeService, tmp_path) -> None:
    heights(X, Y, X + 10, Y + 10, cache_path=tmp_path)
    heights(X, Y, X + 10, Y + 10, cache_path=tmp_path, max_age=DAY)
    assert len(service.requests) == 1


def test_a_stale_patch_is_downloaded_again(service: FakeService, tmp_path) -> None:
    heights(X, Y, X + 10, Y + 10, cache_path=tmp_path)
    _age(tmp_path, days=2)
    heights(X, Y, X + 10, Y + 10, cache_path=tmp_path, max_age=DAY)
    assert len(service.requests) == 2
    # The patch was written again, so it is fresh now.
    heights(X, Y, X + 10, Y + 10, cache_path=tmp_path, max_age=DAY)
    assert len(service.requests) == 2


def test_a_stale_patch_is_used_when_the_service_fails(
    service: FakeService, tmp_path, caplog
) -> None:
    old = heights(X, Y, X + 100, Y + 100, cache_path=tmp_path)
    _age(tmp_path, days=2)
    service.answer = _service_down
    with caplog.at_level(logging.WARNING, logger="hoyde"):
        again = heights(X, Y, X + 100, Y + 100, cache_path=tmp_path, max_age=DAY)
    assert len(service.requests) == 2
    np.testing.assert_array_equal(again.values, old.values)
    (record,) = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert record.name == "hoyde"
    assert "160_6640" in record.getMessage()


def test_a_damaged_patch_is_downloaded_again(service: FakeService, tmp_path, caplog) -> None:
    first = heights(X, Y, X + 100, Y + 100, cache_path=tmp_path)
    (path,) = tmp_path.rglob("*.zlib")
    path.write_bytes(path.read_bytes()[:-10])
    with caplog.at_level(logging.WARNING, logger="hoyde"):
        again = heights(X, Y, X + 100, Y + 100, cache_path=tmp_path)
    assert len(service.requests) == 2
    np.testing.assert_array_equal(again.values, first.values)
    assert "160_6640" in caplog.text
    # The download replaced the damaged patch.
    heights(X, Y, X + 100, Y + 100, cache_path=tmp_path)
    assert len(service.requests) == 2


def test_a_damaged_patch_when_the_service_fails_raises(service: FakeService, tmp_path) -> None:
    heights(X, Y, X + 10, Y + 10, cache_path=tmp_path)
    (path,) = tmp_path.rglob("*.zlib")
    path.write_bytes(b"")
    service.answer = _service_down
    with pytest.raises(ServiceError, match="HTTP 503"):
        heights(X, Y, X + 10, Y + 10, cache_path=tmp_path, max_age=DAY)


def test_a_missing_patch_when_the_service_fails_raises(service: FakeService, tmp_path) -> None:
    service.answer = _service_down
    with pytest.raises(ServiceError, match="HTTP 503"):
        heights(X, Y, X + 10, Y + 10, cache_path=tmp_path, max_age=DAY)
    assert _cached_files(tmp_path) == []


def test_a_failed_write_raises_and_leaves_no_patch(
    service: FakeService, tmp_path, monkeypatch
) -> None:
    def fail(self, target):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        heights(X, Y, X + 10, Y + 10, cache_path=tmp_path)
    assert _cached_files(tmp_path) == []


@pytest.mark.parametrize(
    ("args", "kwargs", "message"),
    [
        ((X, Y, X, Y + 10), {}, "xmin < xmax"),
        ((X + 10, Y, X, Y + 10), {}, "xmin < xmax"),
        ((X, Y, X + 10, Y), {}, "ymin < ymax"),
        ((math.nan, Y, X + 10, Y + 10), {}, "finite"),
        ((X, Y, math.inf, Y + 10), {}, "finite"),
        ((X, -math.inf, X + 10, Y + 10), {}, "finite"),
        ((X, Y, X + 10, Y + 10), {"max_age": DAY}, "cache_path"),
        ((X, Y, X + 10, Y + 10), {"max_age": timedelta(0), "cache_path": "."}, "positive"),
        ((X, Y, X + 10, Y + 10), {"max_age": -DAY, "cache_path": "."}, "positive"),
    ],
)
def test_invalid_input_is_a_value_error(args, kwargs, message) -> None:
    with pytest.raises(ValueError, match=message):
        heights(*args, **kwargs)
