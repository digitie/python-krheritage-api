"""``http_transport`` 주입: 요청 경로·빌림(닫지 않음)·기본 경로·충돌."""

from __future__ import annotations

import httpx
import pytest

from krheritage import HeritageClient
from krheritage._httpx import BorrowedAsyncTransport

pytestmark = pytest.mark.asyncio


class _RecordingTransport(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self.urls: list[str] = []
        self.closed = False

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.urls.append(str(request.url.copy_remove_param("serviceKey")))
        if request.url.path == "/start":
            return httpx.Response(302, headers={"location": "https://example.invalid/final"})
        return httpx.Response(200, content=b'{"resultCode":"00"}')

    async def aclose(self) -> None:
        self.closed = True


async def test_requests_and_redirects_go_through_injected_transport() -> None:
    injected = _RecordingTransport()
    client = HeritageClient(api_key="fake-key", max_rps=1000, http_transport=injected)
    content = await client._transport.get("https://example.invalid/start")
    await client.aclose()

    assert content == b'{"resultCode":"00"}'
    assert injected.urls == ["https://example.invalid/start", "https://example.invalid/final"]
    assert injected.closed is False


async def test_async_with_does_not_close_injected_transport() -> None:
    injected = _RecordingTransport()
    async with HeritageClient(api_key="fake-key", http_transport=injected):
        pass
    assert injected.closed is False


async def test_default_client_uses_httpx_default_transport() -> None:
    client = HeritageClient(api_key="fake-key")
    inner = client._transport._client
    try:
        assert isinstance(inner._transport, httpx.AsyncHTTPTransport)
        assert inner.follow_redirects is True
    finally:
        await client.aclose()


async def test_session_and_http_transport_conflict() -> None:
    async with httpx.AsyncClient() as session:
        with pytest.raises(ValueError, match="mutually exclusive"):
            HeritageClient(
                api_key="fake-key", session=session, http_transport=_RecordingTransport()
            )


def test_borrowed_transport_rejects_non_transport() -> None:
    with pytest.raises(TypeError):
        BorrowedAsyncTransport(object())  # type: ignore[arg-type]
