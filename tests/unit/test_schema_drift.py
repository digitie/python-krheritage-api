"""원천 형식 변경(schema drift) 감지 회귀.

``tests/fixtures/live_keys_2026-12-02.json``은 그날 live 응답의 **key 이름만** 담는다(값 없음).
이 key로는 검사가 조용해야 하고, 선언 필드의 key가 응답 전체에서 사라지면
:class:`SchemaDriftError`가 나야 한다.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import httpx
import pytest

from krheritage import HeritageClient
from krheritage._drift import SourceField, check_schema_drift
from krheritage.exceptions import PayloadParseError, SchemaDriftError
from krheritage.services import EventService, SearchService
from krheritage.services.event import EVENT_SCHEMA
from krheritage.services.search import DETAIL_SCHEMA, IMAGE_SCHEMA, LIST_SCHEMA

FIXTURES = Path(__file__).parents[1] / "fixtures"
LIVE: dict[str, Any] = json.loads((FIXTURES / "live_keys_2026-12-02.json").read_text("utf-8"))
BASE = "http://www.khs.go.kr/cha"

# 숫자·날짜 key는 모델이 해석할 수 있는 자리표시 값을 준다.
_VALUES = {
    "longitude": "126.97",
    "latitude": "37.56",
    "sDate": "20261201",
    "eDate": "20261231",
    "ccbaKdcd": "11",
    "ccbaAsno": "00010000000",
    "ccbaCtcd": "11",
}


class FakeTransport:
    def __init__(self, *responses: bytes) -> None:
        self.responses = list(responses)

    async def get(self, url: str, params: dict[str, Any] | None = None) -> bytes:
        return self.responses.pop(0)

    async def aclose(self) -> None:
        pass


def _item(keys: list[str]) -> str:
    return "".join(f"<{key}>{escape(_VALUES.get(key, 'x'))}</{key}>" for key in keys)


def _live_keys(endpoint: str) -> list[str]:
    sample = LIVE[endpoint]
    return [key for key, count in sample["keys"].items() if count == sample["items"]]


def _list_xml(keys: list[str], rows: int = 2) -> bytes:
    items = "".join(f"<item>{_item(keys)}</item>" for _ in range(rows))
    return (
        f"<result><totalCnt>{rows}</totalCnt><pageIndex>1</pageIndex>"
        f"<pageUnit>{rows}</pageUnit>{items}</result>"
    ).encode()


def _renamed(keys: list[str], aliases: tuple[str, ...]) -> list[str]:
    return [f"renamed_{key}" if key in aliases else key for key in keys]


def _search(*responses: bytes, mode: str = "raise") -> SearchService:
    return SearchService(
        transport=FakeTransport(*responses), base_url=BASE, schema_drift=mode  # type: ignore[arg-type]
    )


async def test_live_list_keys_pass() -> None:
    page = await _search(_list_xml(_live_keys("SearchKindOpenapiList"))).list()
    assert len(page.items) == 2
    assert page.items[0].key.is_complete


@pytest.mark.parametrize("field", sorted(LIST_SCHEMA))
async def test_renamed_list_key_is_schema_drift(field: str) -> None:
    keys = _renamed(_live_keys("SearchKindOpenapiList"), LIST_SCHEMA[field].aliases)
    with pytest.raises(SchemaDriftError) as caught:
        await _search(_list_xml(keys)).list()
    assert field in caught.value.missing_fields
    assert caught.value.endpoint == "SearchKindOpenapiList"
    assert any(key.startswith("renamed_") for key in caught.value.unmapped_keys)


async def test_live_detail_keys_pass() -> None:
    keys = _live_keys("SearchKindOpenapiDt")
    detail = await _search(f"<result><item>{_item(keys)}</item></result>".encode()).details(
        "11", "00010000000", "11"
    )
    assert detail.location_text == "x"


@pytest.mark.parametrize("field", sorted(set(DETAIL_SCHEMA) - set(LIST_SCHEMA)))
async def test_renamed_detail_key_is_schema_drift(field: str) -> None:
    keys = _renamed(_live_keys("SearchKindOpenapiDt"), DETAIL_SCHEMA[field].aliases)
    body = f"<result><item>{_item(keys)}</item></result>".encode()
    with pytest.raises(SchemaDriftError) as caught:
        await _search(body).details("11", "00010000000", "11")
    assert set(caught.value.missing_fields) == {field}


def _event_xml(keys: list[str], rows: int = 2) -> bytes:
    items = "".join(f"<item>{_item(keys)}</item>" for _ in range(rows))
    return f"<result>{items}</result>".encode()


async def test_live_event_fixture_and_keys_pass() -> None:
    fixture = (FIXTURES / "event_list_2026_10.xml").read_bytes()
    events = await EventService(transport=FakeTransport(fixture), base_url=BASE).by_month(
        year=2026, month=10
    )
    assert events
    events = await EventService(
        transport=FakeTransport(_event_xml(_live_keys("selectEventListOpenapi"))), base_url=BASE
    ).by_month(year=2026, month=12)
    assert len(events) == 2


@pytest.mark.parametrize("field", sorted(EVENT_SCHEMA))
async def test_renamed_event_key_is_schema_drift(field: str) -> None:
    keys = _renamed(_live_keys("selectEventListOpenapi"), EVENT_SCHEMA[field].aliases)
    service = EventService(transport=FakeTransport(_event_xml(keys)), base_url=BASE)
    with pytest.raises(SchemaDriftError) as caught:
        await service.by_month(year=2026, month=12)
    assert field in caught.value.missing_fields


async def test_event_empty_cdata_values_are_not_drift() -> None:
    keys = _live_keys("selectEventListOpenapi")
    items = "".join(f"<{key}><![CDATA[]]></{key}>" for key in keys)
    service = EventService(
        transport=FakeTransport(f"<result><item>{items}</item></result>".encode()), base_url=BASE
    )
    events = await service.by_month(year=2026, month=12)
    assert events[0].place is None


async def test_empty_month_is_not_drift() -> None:
    service = EventService(transport=FakeTransport(b"<result></result>"), base_url=BASE)
    assert await service.by_month(year=2026, month=12) == ()


async def test_live_image_fixture_passes() -> None:
    fixture = (FIXTURES / "image_list_11_0000010000000_11.xml").read_bytes()
    images = await _search(fixture).images("11", "0000010000000", "11")
    assert len(images) == 28


@pytest.mark.parametrize("field", sorted(IMAGE_SCHEMA))
async def test_renamed_image_tag_is_drift_not_zero_images(field: str) -> None:
    fixture = (FIXTURES / "image_list_11_0000010000000_11.xml").read_bytes()
    tag = IMAGE_SCHEMA[field].aliases[0].encode()
    renamed = fixture.replace(b"<" + tag + b">", b"<new" + tag + b">").replace(
        b"</" + tag + b">", b"</new" + tag + b">"
    )
    with pytest.raises(SchemaDriftError) as caught:
        await _search(renamed).images("11", "0000010000000", "11")
    assert set(caught.value.missing_fields) == {field}


async def test_sparse_key_in_some_rows_is_not_drift() -> None:
    full = _live_keys("SearchKindOpenapiList")
    partial = [key for key in full if key != "ccbaAdmin"]
    body = (
        "<result><totalCnt>2</totalCnt>"
        f"<item>{_item(partial)}</item><item>{_item(full)}</item></result>"
    ).encode()
    page = await _search(body).list()
    assert [item.owner for item in page.items] == [None, "x"]


async def test_warn_mode_logs_and_keeps_none(caplog: pytest.LogCaptureFixture) -> None:
    live = _live_keys("SearchKindOpenapiList")
    keys = ["ccbaOwner" if key == "ccbaAdmin" else key for key in live]
    with caplog.at_level(logging.WARNING, logger="krheritage"):
        page = await _search(_list_xml(keys), mode="warn").list()
    assert page.items[0].owner is None
    assert "SearchKindOpenapiList schema drift" in caplog.text
    assert "ccbaOwner" in caplog.text


async def test_html_error_page_is_not_an_empty_success() -> None:
    page = b"\r\n\r\n<html><head><title>error</title></head><body>oops</body></html>"
    with pytest.raises(PayloadParseError, match="HTML page"):
        await _search(page).list()
    with pytest.raises(PayloadParseError, match="HTML page"):
        await _search(page).images("11", "x", "11")
    with pytest.raises(PayloadParseError, match="HTML page"):
        await EventService(transport=FakeTransport(page), base_url=BASE).by_month(
            year=2026, month=12
        )


def test_messages_carry_no_values() -> None:
    with pytest.raises(SchemaDriftError) as caught:
        check_schema_drift(
            "x", [{"secretKey": "SENSITIVE"}], {"name": SourceField(("nm",), True, "실측")}
        )
    assert "SENSITIVE" not in str(caught.value)
    assert caught.value.unmapped_keys == ("secretKey",)
    assert isinstance(caught.value, PayloadParseError)


async def test_client_passes_mode_to_services() -> None:
    async with httpx.AsyncClient() as session:
        async with HeritageClient(session=session, schema_drift="warn") as client:
            assert client.search.schema_drift == "warn"
            assert client.event.schema_drift == "warn"
    with pytest.raises(ValueError, match="schema_drift"):
        HeritageClient(schema_drift="ignore")  # type: ignore[arg-type]


# --- 적대 리뷰 반영(2026-12-02) ---------------------------------------------


async def test_xhtml_error_page_with_namespace_is_not_an_empty_success() -> None:
    page = (
        b'<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml">'
        b"<body>error</body></html>"
    )
    with pytest.raises(PayloadParseError, match="HTML page"):
        await _search(page).list()


def test_every_declared_field_is_verified() -> None:
    for table in (LIST_SCHEMA, DETAIL_SCHEMA, IMAGE_SCHEMA, EVENT_SCHEMA):
        assert all(spec.verified for spec in table.values())


def test_unverified_field_alone_only_warns(caplog: pytest.LogCaptureFixture) -> None:
    schema = {
        "name": SourceField(("nm",), True, "실측"),
        "tel": SourceField(("tel",), False, "명세"),
    }
    with caplog.at_level(logging.WARNING, logger="krheritage"):
        check_schema_drift("x", [{"nm": ""}], schema)
    assert "tel<-['tel'][미검증]" in caplog.text
    with pytest.raises(SchemaDriftError) as caught:
        check_schema_drift("x", [{"other": ""}], schema)
    assert caught.value.unverified_fields == ("tel",)


def test_every_drift_is_logged_with_names_only(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="krheritage"):
        with pytest.raises(SchemaDriftError):
            check_schema_drift(
                "x", [{"other": "SENSITIVE"}], {"name": SourceField(("nm",), True, "실측")}
            )
    assert "x schema drift" in caplog.text
    assert "SENSITIVE" not in caplog.text
