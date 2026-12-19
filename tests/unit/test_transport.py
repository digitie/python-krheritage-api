from __future__ import annotations

import json
import warnings

import httpx
import pytest

from krheritage.config import HeritageConfig
from krheritage.exceptions import PayloadParseError, TransportError
from krheritage.transport import AsyncHttpxTransport, parse_payload, resolve
from krheritage.transport.client import _with_service_key


def test_alias_resolution_warns_for_recode_url() -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        resolved = resolve("https://apis.data.go.kr/1550246/recodeImageView")

    assert resolved == "https://apis.data.go.kr/1550246/recordImageView"
    assert any(issubclass(item.category, DeprecationWarning) for item in caught)


def test_parse_json_payload() -> None:
    assert parse_payload(b'{"resultCode":"00"}') == {"resultCode": "00"}


def test_parse_json_payload_with_utf8_bom() -> None:
    assert parse_payload(b'\xef\xbb\xbf{"resultCode":"00"}') == {"resultCode": "00"}


def test_parse_json_payload_converts_unicode_decode_error_to_payload_parse_error() -> None:
    with pytest.raises(PayloadParseError, match="invalid JSON payload"):
        parse_payload(b'{"bad":"\x80\xff"}')


def test_parse_xml_payload() -> None:
    parsed = parse_payload(b"<result><item><name>A</name></item></result>")

    assert parsed == {"result": {"item": {"name": "A"}}}


def test_parse_xml_ignores_comments_and_processing_instructions() -> None:
    xml = (
        b"<result><!-- top comment --><?pi target?>"
        b"<item><name>Sungnyemun<!-- inline --></name></item></result>"
    )
    parsed = parse_payload(xml)

    assert parsed == {"result": {"item": {"name": "Sungnyemun"}}}
    json.dumps(parsed)


async def test_transport_redacts_inline_secrets_even_without_config_api_key() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, request=request)

    config = HeritageConfig.from_env(api_key="", max_rps=100)
    transport = AsyncHttpxTransport(
        config,
        http_transport=httpx.MockTransport(_handler),
    )
    try:
        with pytest.raises(TransportError) as exc_info:
            await transport.get(
                "https://apis.data.go.kr/op?ServiceKey=INLINE_SECRET_1&certKey=INLINE_SECRET_2"
            )
    finally:
        await transport.aclose()

    message = str(exc_info.value)
    assert "INLINE_SECRET_1" not in message
    assert "INLINE_SECRET_2" not in message
    assert exc_info.value.status_code == 403
    assert exc_info.value.retryable is False


async def test_transport_4xx_and_deterministic_errors_are_not_retryable() -> None:
    calls = 0

    def _not_found(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(404, request=request)

    config = HeritageConfig.from_env(api_key="", max_rps=100)
    transport = AsyncHttpxTransport(config, http_transport=httpx.MockTransport(_not_found))
    try:
        with pytest.raises(TransportError) as exc_info:
            await transport.get("https://www.khs.go.kr/cha/missing")
    finally:
        await transport.aclose()

    assert calls == 1
    assert exc_info.value.status_code == 404
    assert exc_info.value.retryable is False

    redirect_calls = 0

    def _too_many_redirects(request: httpx.Request) -> httpx.Response:
        nonlocal redirect_calls
        redirect_calls += 1
        raise httpx.TooManyRedirects(
            "Too many redirects for https://apis.data.go.kr/op?serviceKey=SECRET_TOK"
        )

    transport2 = AsyncHttpxTransport(
        config, http_transport=httpx.MockTransport(_too_many_redirects)
    )
    try:
        with pytest.raises(TransportError) as exc_info2:
            await transport2.get("https://apis.data.go.kr/op")
    finally:
        await transport2.aclose()

    assert redirect_calls == 1
    assert exc_info2.value.retryable is False
    assert "SECRET_TOK" not in str(exc_info2.value)


async def test_transport_ignores_malformed_content_length_header() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-length": "not-a-number"},
            content=b'{"ok":true}',
            request=request,
        )

    config = HeritageConfig.from_env(api_key="", max_rps=100)
    transport = AsyncHttpxTransport(config, http_transport=httpx.MockTransport(_handler))
    try:
        body = await transport.get("https://www.khs.go.kr/cha/test")
    finally:
        await transport.aclose()

    assert body == b'{"ok":true}'


def test_with_service_key_uses_configured_host_and_avoids_duplicate() -> None:
    assert _with_service_key(
        "https://proxy.example.com/op",
        {"page": 1},
        "SECRET",
        data_go_kr_host="proxy.example.com",
    ) == {"page": 1, "serviceKey": "SECRET"}

    assert _with_service_key(
        "https://proxy.example.com/op?serviceKey=EXISTING",
        {"page": 1},
        "SECRET",
        data_go_kr_host="proxy.example.com",
    ) == {"page": 1}

