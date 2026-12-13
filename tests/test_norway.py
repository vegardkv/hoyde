from importlib.resources import files

import pytest

from hoyde._norway import in_norway
from hoyde._patch import Patch


def test_the_list_is_sorted_without_duplicates() -> None:
    names = files("hoyde").joinpath("norway.txt").read_text().splitlines()
    assert names
    assert names == sorted(set(names))
    for name in names:
        x, y = name.split("_")
        assert int(x) * 1000 % 10_000 == 0
        assert int(y) * 1000 % 10_000 == 0


@pytest.mark.parametrize(
    ("x", "y"),
    [
        (140_000, 6_850_000),  # Galdhøpiggen
        (260_000, 6_640_000),  # Oslo
        (880_000, 7_930_000),  # Nordkapp
        (370_000, 7_260_000),  # Brønnøysund
        (650_000, 7_730_000),  # Tromsø
    ],
)
def test_in_norway(x: int, y: int) -> None:
    assert in_norway(Patch(x, y))


@pytest.mark.parametrize(
    ("x", "y"),
    [
        (-70_000, 6_420_000),  # the North Sea, 120 km south-west of Jæren
        (670_000, 6_580_000),  # Stockholm
    ],
)
def test_not_in_norway(x: int, y: int) -> None:
    assert not in_norway(Patch(x, y))
