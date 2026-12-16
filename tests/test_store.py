import logging
import zlib
from pathlib import Path

import numpy as np
import pytest

from hoyde._patch import PATCH_CELLS, Patch
from hoyde._store import DirectoryStore, decode, encode, from_decimetres, to_decimetres

PATCH = Patch(160_000, 6_640_000)
SHAPE = (PATCH_CELLS, PATCH_CELLS)


def decimetres(seed: int = 0) -> np.ndarray:
    """Heights in whole decimetres: random, with NaN, negatives and the extremes."""
    rng = np.random.default_rng(seed)
    values = (rng.integers(-32767, 32768, SHAPE) / 10).astype(np.float32)
    extremes = np.array([3276.7, -3276.7], np.float32)
    values[0, :] = np.tile(extremes, PATCH_CELLS // 2)  # every difference wraps around
    values[1, :] = 0.0
    values[2, :10] = np.nan
    values[3, :] = np.float32(-0.3)
    return values


def test_encoding_round_trip_is_exact() -> None:
    values = decimetres()
    decoded = decode(encode(values))
    assert decoded.dtype == np.float32
    np.testing.assert_array_equal(decoded, values)  # NaN equals NaN here


def test_a_round_trip_rounds_to_the_nearest_decimetre() -> None:
    values = np.full(SHAPE, 100.04, np.float32)
    values[0, 0], values[0, 1], values[0, 2] = 100.06, -0.04, -0.06
    decoded = decode(encode(values))
    assert decoded[0, 0] == np.float32(100.1)
    assert decoded[0, 1] == np.float32(0.0)
    assert decoded[0, 2] == np.float32(-0.1)
    assert decoded[1, 0] == np.float32(100.0)
    assert np.abs(decoded - values).max() <= 0.05 + 1e-4


@pytest.mark.parametrize("height", [3276.8, -3276.8, 9000.0, np.inf, -np.inf])
def test_a_height_out_of_range_is_refused(height: float) -> None:
    values = np.zeros(SHAPE, np.float32)
    values[500, 500] = height
    with pytest.raises(ValueError, match="outside the range"):
        encode(values)


def test_decimetres_are_an_exact_round_trip_of_metres() -> None:
    dm = np.arange(-32768, 32768, dtype=np.int16)
    np.testing.assert_array_equal(to_decimetres(from_decimetres(dm)), dm)


def test_encode_refuses_the_wrong_shape() -> None:
    with pytest.raises(ValueError, match="a patch is"):
        encode(np.zeros((10, 10), np.float32))


def test_decode_refuses_the_wrong_size() -> None:
    with pytest.raises(ValueError, match="bytes"):
        decode(zlib.compress(b"\0" * 10))


def test_a_patch_of_sea_is_a_few_kb() -> None:
    assert len(encode(np.zeros(SHAPE, np.float32))) < 10_000


def test_a_missing_patch_reads_as_none(tmp_path) -> None:
    assert DirectoryStore(tmp_path).read(PATCH) is None


def test_write_then_read(tmp_path) -> None:
    store = DirectoryStore(tmp_path)
    values = decimetres()
    store.write(PATCH, values)
    stored = store.read(PATCH)
    assert stored is not None
    np.testing.assert_array_equal(stored.values, values)
    assert stored.written.timestamp() == pytest.approx(
        (tmp_path / "v1" / "160_6640.zlib").stat().st_mtime
    )


def test_layout(tmp_path) -> None:
    DirectoryStore(tmp_path).write(Patch(-110_000, 6_390_000), np.zeros(SHAPE, np.float32))
    assert [p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()] == [
        "v1/-110_6390.zlib"
    ]


def test_a_partial_file_is_never_read(tmp_path) -> None:
    """What a killed process leaves behind."""
    store = DirectoryStore(tmp_path)
    partial = store.path(PATCH).with_name(".partial-abc123")
    partial.parent.mkdir(parents=True)
    partial.write_bytes(encode(decimetres()))
    assert store.read(PATCH) is None


def test_a_failed_write_leaves_no_patch(tmp_path, monkeypatch) -> None:
    def fail(self, target):
        raise OSError("disk on fire")

    monkeypatch.setattr(Path, "replace", fail)
    store = DirectoryStore(tmp_path)
    with pytest.raises(OSError, match="disk on fire"):
        store.write(PATCH, decimetres())
    assert store.read(PATCH) is None
    assert list(store.path(PATCH).parent.iterdir()) == []


def test_a_failed_replace_of_an_existing_patch_keeps_the_old_one(
    tmp_path, monkeypatch, caplog
) -> None:
    """On Windows os.replace fails while another process has the file open."""
    store = DirectoryStore(tmp_path)
    old = decimetres(seed=1)
    store.write(PATCH, old)

    def fail(self, target):
        raise PermissionError("in use")

    monkeypatch.setattr(Path, "replace", fail)
    with caplog.at_level(logging.WARNING, logger="hoyde"):
        store.write(PATCH, decimetres(seed=2))
    assert "could not replace" in caplog.text
    stored = store.read(PATCH)
    assert stored is not None
    np.testing.assert_array_equal(stored.values, old)
    assert [p.name for p in store.path(PATCH).parent.iterdir()] == ["160_6640.zlib"]


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"", id="empty"),
        pytest.param(b"not zlib", id="not zlib"),
        pytest.param(encode(np.zeros(SHAPE, np.float32))[:-10], id="truncated"),
        pytest.param(zlib.compress(b"\0" * 10), id="wrong length"),
    ],
)
def test_a_damaged_patch_reads_as_missing(tmp_path, caplog, data: bytes) -> None:
    store = DirectoryStore(tmp_path)
    store.path(PATCH).parent.mkdir(parents=True)
    store.path(PATCH).write_bytes(data)
    with caplog.at_level(logging.WARNING, logger="hoyde"):
        assert store.read(PATCH) is None
    assert str(store.path(PATCH)) in caplog.text
    assert store.path(PATCH).read_bytes() == data  # not deleted
