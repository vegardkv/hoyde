import io
import logging

import httpx
import numpy as np
import pytest
import tifffile
from conftest import FakeService, geotiff, known_heights, tiff_response

from hoyde import ServiceError, _wcs
from hoyde._patch import Patch
from hoyde._wcs import fetch

PATCH = Patch(33, 160_000, 6_640_000)


def test_the_request(service: FakeService) -> None:
    fetch(Patch(32, -110_000, 6_390_000))
    (request,) = service.requests
    assert request.method == "GET"
    assert str(request.url.copy_with(query=None)) == (
        "https://wcs.geonorge.no/skwms1/wcs.hoyde-dtm-nhm-25832"
    )
    assert dict(request.url.params) == {
        "service": "WCS",
        "version": "1.0.0",
        "request": "GetCoverage",
        "coverage": "nhm_dtm_topo_25832",
        "crs": "EPSG:25832",
        "bbox": "-110000,6390000,-100000,6400000",
        "width": "1000",
        "height": "1000",
        "format": "GeoTIFF",
        "interpolation": "nearest neighbor",
    }
    assert request.headers["user-agent"].startswith("hoyde/")
    assert "+https://github.com/vegardkv/hoyde" in request.headers["user-agent"]


def test_a_good_answer(service: FakeService) -> None:
    values = fetch(PATCH)
    assert values.dtype == np.float32
    np.testing.assert_array_equal(values, known_heights(160_000, 6_650_000, 1000, 1000))


def test_values_come_back_rounded_to_decimetres(service: FakeService) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        values = np.full((1000, 1000), 123.456, np.float32)
        return tiff_response(geotiff(values, west=160_000, north=6_650_000))

    service.answer = answer
    assert np.all(fetch(PATCH) == np.float32(123.5))


def test_declared_nodata_becomes_nan(service: FakeService) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        values = np.full((1000, 1000), 12.0, np.float32)
        values[0, :3] = -9999.0
        return tiff_response(geotiff(values, west=160_000, north=6_650_000, nodata="-9999"))

    service.answer = answer
    values = fetch(PATCH)
    assert np.isnan(values[0, :3]).all()
    assert (values[0, 3:] == 12.0).all()


def test_one_debug_record_per_request(service: FakeService, caplog) -> None:
    with caplog.at_level(logging.DEBUG, logger="hoyde"):
        fetch(PATCH)
        fetch(Patch(33, 170_000, 6_640_000))
    records = [r for r in caplog.records if r.name == "hoyde" and r.levelno == logging.DEBUG]
    assert len(records) == len(service.requests) == 2


def _tiff(**kwargs) -> bytes:
    shape = kwargs.pop("shape", (1000, 1000))
    values = kwargs.pop("values", np.zeros(shape, np.float32))
    kwargs.setdefault("west", 160_000)
    kwargs.setdefault("north", 6_650_000)
    return geotiff(values, **kwargs)


def _plain_tiff() -> bytes:
    buffer = io.BytesIO()
    tifffile.imwrite(buffer, np.zeros((1000, 1000), np.float32), photometric="minisblack")
    return buffer.getvalue()


def _out_of_range() -> np.ndarray:
    values = np.zeros((1000, 1000), np.float32)
    values[10, 10] = 4000.0  # in feet, say
    return values


XML_EXCEPTION = "application/vnd.ogc.se_xml"
EXCEPTION = (
    b'<?xml version="1.0" encoding="UTF-8" ?><ServiceExceptionReport version="1.2.0">'
    b'<ServiceException code="InvalidParameterValue">parameter BBOX is invalid'
    b"</ServiceException></ServiceExceptionReport>"
)

BAD_ANSWERS = {
    "status": (httpx.Response(503, content=b"busy"), "HTTP 503"),
    "content type": (
        httpx.Response(200, headers={"content-type": XML_EXCEPTION}, content=EXCEPTION),
        "BBOX is invalid",
    ),
    "not a tiff": (tiff_response(b"<html>maintenance</html>"), "not a readable GeoTIFF"),
    "shape": (tiff_response(_tiff(shape=(999, 1000))), "shape"),
    "bands": (tiff_response(_tiff(shape=(1000, 1000, 3))), "shape"),
    "tiepoint": (tiff_response(_tiff(west=160_010)), "ModelTiepoint"),
    "scale": (tiff_response(_tiff(scale=1.0)), "ModelPixelScale"),
    "no georeferencing": (tiff_response(_plain_tiff()), "ModelTiepoint"),
    "out of range": (tiff_response(_tiff(values=_out_of_range())), "outside the range"),
    "nodata": (tiff_response(_tiff(nodata="none")), "GDAL_NODATA"),
}


@pytest.mark.parametrize("name", BAD_ANSWERS)
def test_a_bad_answer_is_a_service_error_that_names_the_patch(
    service: FakeService, name: str
) -> None:
    response, message = BAD_ANSWERS[name]
    service.answer = lambda request: response
    with pytest.raises(ServiceError, match=message) as info:
        fetch(PATCH)
    assert "25833/160_6640" in str(info.value)


def test_a_network_error_is_a_service_error(service: FakeService) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route to host", request=request)

    service.answer = answer
    with pytest.raises(ServiceError, match="25833/160_6640") as info:
        fetch(PATCH)
    assert isinstance(info.value.__cause__, httpx.ConnectError)


def test_one_client_per_process(monkeypatch) -> None:
    monkeypatch.setattr(_wcs, "_client", None)
    client = _wcs._get_client()
    assert _wcs._get_client() is client
    assert client.timeout.read == 180.0
