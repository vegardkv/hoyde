from importlib.resources import files

import pytest

from hoyde._norway import in_norway
from hoyde._patch import EPSG, Patch


@pytest.mark.parametrize("epsg", EPSG.values())
def test_each_list_is_sorted_without_duplicates(epsg: int) -> None:
    names = files("hoyde").joinpath(f"norway_{epsg}.txt").read_text().splitlines()
    assert names
    assert names == sorted(set(names))
    for name in names:
        x, y = name.split("_")
        assert int(x) * 1000 % 10_000 == 0
        assert int(y) * 1000 % 10_000 == 0


@pytest.mark.parametrize(
    ("zone", "x", "y"),
    [
        (32, 460_000, 6_830_000),  # Galdhøpiggen
        (33, 140_000, 6_850_000),  # Galdhøpiggen
        (33, 260_000, 6_640_000),  # Oslo
        (33, 880_000, 7_930_000),  # Nordkapp
        (35, 450_000, 7_890_000),  # Nordkapp
        (35, 340_000, 7_660_000),  # Kautokeino
    ],
)
def test_in_norway(zone: int, x: int, y: int) -> None:
    assert in_norway(Patch(zone, x, y))


@pytest.mark.parametrize(
    ("zone", "x", "y"),
    [
        (32, 290_000, 6_380_000),  # the North Sea, 120 km south-west of Jæren
        (33, -70_000, 6_420_000),  # the same place, inside zone 33's service
        (33, 670_000, 6_580_000),  # Stockholm
        (32, 1_010_000, 6_610_000),  # Stockholm, outside zone 32's service
        (35, -490_000, 6_970_000),  # Galdhøpiggen, outside zone 35's service
    ],
)
def test_not_in_norway(zone: int, x: int, y: int) -> None:
    assert not in_norway(Patch(zone, x, y))
