from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from krheritage.exceptions import ApiErrorResponse
from krheritage.models import HeritageDetail, HeritageImage
from krheritage.services import HeritageDetailService, SearchService
from krheritage.services._payload import image_rows

_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "image_list_11_0000010000000_11.xml"


class FakeTransport:
    def __init__(self, *responses: bytes) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, dict[str, Any] | None]] = []

    async def get(self, url: str, params: dict[str, Any] | None = None) -> bytes:
        self.calls.append((url, params))
        return self.responses.pop(0)

    async def aclose(self) -> None:
        pass


async def test_images_parses_live_fixture_in_document_order() -> None:
    transport = FakeTransport(_FIXTURE.read_bytes())
    service = SearchService(transport=transport, base_url="https://www.khs.go.kr/cha")

    images = await service.images("11", "0000010000000", "11")

    assert transport.calls == [
        (
            "https://www.khs.go.kr/cha/SearchImageOpenapi.do",
            {"ccbaKdcd": "11", "ccbaAsno": "0000010000000", "ccbaCtcd": "11"},
        )
    ]
    # totalCnt=28 in the fixture — every run becomes one row, in order.
    assert len(images) == 28
    assert [image.sn for image in images] == list(range(1, 29))
    first = images[0]
    assert first.image_url == (
        "http://www.khs.go.kr/unisearch/images/national_treasure/2685609.jpg"
    )
    assert first.image_nuri == "B/F"
    assert first.description == "봄 숭례문(2015)"
    # imageNuri is passed through verbatim — the provider does not map it to a license.
    assert {image.image_nuri for image in images} == {"A/F", "B/F", "C/F", "D/F"}
    assert images[-1].description == "서울 숭례문_홍예기석 (촬영년도 : 2015년)"


def test_image_rows_recovers_rows_when_a_tag_is_missing() -> None:
    body = b"""<result><item>
        <sn>1</sn><imageNuri>B/F</imageNuri><imageUrl>http://x/1.jpg</imageUrl>
        <sn>2</sn><imageUrl>http://x/2.jpg</imageUrl><ccimDesc>two</ccimDesc>
        <sn>3</sn><imageNuri>D/F</imageNuri><imageUrl>http://x/3.jpg</imageUrl><ccimDesc></ccimDesc>
    </item></result>"""
    assert image_rows(body) == [
        {"sn": "1", "imageNuri": "B/F", "imageUrl": "http://x/1.jpg"},
        {"sn": "2", "imageUrl": "http://x/2.jpg", "ccimDesc": "two"},
        {"sn": "3", "imageNuri": "D/F", "imageUrl": "http://x/3.jpg", "ccimDesc": ""},
    ]


def test_image_rows_accepts_one_image_per_item() -> None:
    body = b"""<result>
        <item><sn>1</sn><imageUrl>http://x/1.jpg</imageUrl></item>
        <item><sn>2</sn><imageUrl>http://x/2.jpg</imageUrl></item>
    </result>"""
    assert [row["imageUrl"] for row in image_rows(body)] == ["http://x/1.jpg", "http://x/2.jpg"]


async def test_images_drops_rows_without_url_and_blank_values() -> None:
    body = b"""<result><totalCnt>2</totalCnt><item>
        <sn>1</sn><imageNuri> </imageNuri><imageUrl></imageUrl><ccimDesc>none</ccimDesc>
        <sn>2</sn><imageNuri></imageNuri><imageUrl>http://x/2.jpg</imageUrl><ccimDesc> </ccimDesc>
    </item></result>"""
    service = SearchService(transport=FakeTransport(body), base_url="https://h/cha")

    (image,) = await service.images("11", "1", "11")

    assert image == HeritageImage(sn=2, imageUrl="http://x/2.jpg")
    assert image.image_nuri is None
    assert image.description is None


async def test_images_empty_result_is_empty_tuple() -> None:
    body = b"<result><totalCnt>0</totalCnt></result>"
    service = SearchService(transport=FakeTransport(body), base_url="https://h/cha")
    assert await service.images("11", "1", "11") == ()


async def test_images_raises_on_error_envelope() -> None:
    body = b"""<OpenAPI_ServiceResponse><cmmMsgHeader>
        <errMsg>SERVICE ERROR</errMsg><returnAuthMsg>INVALID_REQUEST_PARAMETER_ERROR</returnAuthMsg>
        <returnReasonCode>10</returnReasonCode>
    </cmmMsgHeader></OpenAPI_ServiceResponse>"""
    service = SearchService(transport=FakeTransport(body), base_url="https://h/cha")
    with pytest.raises(ApiErrorResponse):
        await service.images("11", "1", "11")


async def test_detail_service_delegates_images() -> None:
    transport = FakeTransport(_FIXTURE.read_bytes())
    service = HeritageDetailService(
        search=SearchService(transport=transport, base_url="https://www.khs.go.kr/cha")
    )
    assert len(await service.images("11", "0000010000000", "11")) == 28


def test_heritage_detail_images_default_empty_and_attachable() -> None:
    detail = HeritageDetail.model_validate(
        {
            "key": {"ccbaKdcd": "11", "ccbaAsno": "1", "ccbaCtcd": "11"},
            "ccbaMnm1": "x",
        }
    )
    assert detail.images == ()
    image = HeritageImage(sn=1, imageUrl="http://x/1.jpg", imageNuri="B/F")
    assert detail.model_copy(update={"images": (image,)}).images == (image,)
