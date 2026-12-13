"""Tests against Kartverket's real service: skipped by default, run before each release with
`uv run pytest -m live`."""

import numpy as np
import pytest

from hoyde import _wcs, heights
from hoyde._patch import Patch

pytestmark = pytest.mark.live

# The patch around Galdhøpiggen, 2469 m.
GALDHOPIGGEN = Patch(140_000, 6_850_000)


@pytest.fixture(autouse=True)
def real_service(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_wcs, "_client", None)


def test_galdhopiggen(tmp_path) -> None:
    xmin, ymin, xmax, ymax = GALDHOPIGGEN.bounds
    result = heights(xmin, ymin, xmax, ymax, cache_path=tmp_path)
    assert result.values.shape == (1000, 1000)
    # A 10 m cell is one sample of the 1 m model, so it misses the summit by a little:
    # 2468.5 m in December 2026.
    assert 2467.5 <= np.nanmax(result.values) <= 2469.5
    assert not np.isnan(result.values).any()
    again = heights(xmin, ymin, xmax, ymax, cache_path=tmp_path)
    np.testing.assert_array_equal(again.values, result.values)


@pytest.mark.parametrize(
    ("x", "y"),
    [
        (420_000, 7_290_000),  # the Vefsn valley south of Mosjøen: 0.0 in zone 32's service
        (658_000, 7_729_000),  # east of Tromsø: 0.0 in zone 35's service
    ],
)
def test_land_the_other_zones_lack_has_heights(x: int, y: int) -> None:
    """Why hoyde asks zone 33's service alone; see `_wcs`. Both places are land throughout."""
    values = heights(x - 1000, y - 1000, x + 1000, y + 1000).values
    assert values.min() > 10.0
    assert not np.isnan(values).any()


def test_overlapping_requests_agree() -> None:
    """The grid is fixed: a request 5 km north-east of a patch agrees with it, cell for cell."""
    patch = _wcs.fetch(GALDHOPIGGEN)
    shifted = _wcs.fetch(Patch(GALDHOPIGGEN.x + 5_000, GALDHOPIGGEN.y + 5_000))
    np.testing.assert_array_equal(patch[:500, 500:], shifted[500:, :500])
