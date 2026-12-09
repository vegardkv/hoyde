from hoyde._patch import PATCH_M, Patch, patches


def test_name_is_the_south_west_corner_in_km() -> None:
    assert Patch(33, 160_000, 6_640_000).name == "160_6640"
    assert Patch(33, -110_000, 6_390_000).name == "-110_6390"
    assert str(Patch(32, 460_000, 6_830_000)) == "25832/460_6830"


def test_bounds() -> None:
    assert Patch(33, -110_000, 6_390_000).bounds == (-110_000, 6_390_000, -100_000, 6_400_000)


def test_a_bbox_inside_one_patch() -> None:
    assert patches(33, 161_000, 6_641_000, 162_000, 6_642_000) == [Patch(33, 160_000, 6_640_000)]


def test_a_bbox_that_ends_on_a_patch_edge_does_not_touch_the_next() -> None:
    assert patches(33, 160_000, 6_640_000, 170_000, 6_650_000) == [Patch(33, 160_000, 6_640_000)]


def test_a_bbox_across_a_corner_lists_four_patches_north_to_south_west_to_east() -> None:
    assert [p.name for p in patches(33, 165_000, 6_645_000, 175_000, 6_655_000)] == [
        "160_6650",
        "170_6650",
        "160_6640",
        "170_6640",
    ]


def test_negative_corners() -> None:
    assert [p.name for p in patches(33, -15_000, 6_400_000, 5_000, 6_400_010)] == [
        "-20_6400",
        "-10_6400",
        "0_6400",
    ]


def test_patch_is_ten_km() -> None:
    assert PATCH_M == 10_000
