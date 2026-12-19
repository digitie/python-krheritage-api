from __future__ import annotations

from typing import Any, Protocol

import httpx

from krheritage._httpx import BorrowedAsyncTransport, send_after_token
from krheritage._ratelimit import AsyncTokenBucket
from krheritage.config import HeritageConfig
from krheritage.debug import SENSITIVE_KEYS, redact_sensitive
from krheritage.exceptions import TransportError
from krheritage.transport._aliases import resolve
from krheritage.transport.retry import retry_transport


class Transport(Protocol):
    async def get(self, url: str, params: dict[str, Any] | None = None) -> bytes: ...

    async def aclose(self) -> None: ...


_MAX_RESPONSE_BYTES = 50 * 1024 * 1024
_SENSITIVE_QUERY_KEYS = SENSITIVE_KEYS | {"token", "key"}
_NON_RETRYABLE_HTTP_ERRORS = (
    httpx.TooManyRedirects,
    httpx.UnsupportedProtocol,
    httpx.DecodingError,
    httpx.InvalidURL,
)


def _redacted_status_message(exc: httpx.HTTPStatusError) -> str:
    safe_url = exc.request.url
    for key in list(safe_url.params.keys()):
        if key.lower() in _SENSITIVE_QUERY_KEYS:
            safe_url = safe_url.copy_remove_param(key)
    return f"HTTP {exc.response.status_code} error for url '{safe_url}'"


class AsyncHttpxTransport:
    """httpx-backed asynchronous transport with aliases, retry, and rate limiting."""

    def __init__(
        self,
        config: HeritageConfig,
        *,
        timeout: float = 30.0,
        rate_limiter: AsyncTokenBucket | None = None,
        session: httpx.AsyncClient | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        """``http_transport``: 내부 httpx client가 거칠 transport(예: 호출 로그 래퍼).

        timeout·redirect 설정은 그대로 두고 transport만 바꾼다. 빌려 쓰므로 닫지 않는다 —
        수명은 호출자가 관리한다. transport 수준 설정(연결 한도·재시도·TLS)은
        호출자 몫이다. ``session``과 함께 줄 수 없다(``ValueError``).
        """
        if session is not None and http_transport is not None:
            raise ValueError("session and http_transport are mutually exclusive")
        self.rate_limiter = (
            rate_limiter if rate_limiter is not None else AsyncTokenBucket(config.max_rps)
        )
        if session is not None and not isinstance(session, httpx.AsyncClient):
            raise TypeError("session must be httpx.AsyncClient")
        self._owns_client = session is None
        self._client = (
            session
            if session is not None
            else httpx.AsyncClient(
                timeout=timeout,
                follow_redirects=True,
                transport=(
                    BorrowedAsyncTransport(http_transport) if http_transport is not None else None
                ),
            )
        )
        self._closed = False
        self._api_key = config.api_key
        self._data_go_kr_host = httpx.URL(config.data_go_kr_base_url).host

    @retry_transport
    async def get(self, url: str, params: dict[str, Any] | None = None) -> bytes:
        if self._closed:
            raise RuntimeError("HeritageClient is closed")
        await self.rate_limiter.acquire()
        resolved_url = resolve(url)
        request_params = _with_service_key(
            resolved_url, params, self._api_key, self._data_go_kr_host
        )
        try:
            request = self._client.build_request("GET", resolved_url, params=request_params)
            response = await send_after_token(self._client, request, self.rate_limiter, stream=True)
            try:
                response.raise_for_status()
                content_length = response.headers.get("content-length")
                if content_length is not None:
                    try:
                        parsed_length = int(content_length.strip())
                    except ValueError:
                        parsed_length = None
                    if parsed_length is not None and parsed_length > _MAX_RESPONSE_BYTES:
                        raise TransportError(
                            f"response body exceeds {_MAX_RESPONSE_BYTES} byte limit",
                            retryable=False,
                        )
                chunks = bytearray()
                async for chunk in response.aiter_bytes():
                    chunks += chunk
                    if len(chunks) > _MAX_RESPONSE_BYTES:
                        raise TransportError(
                            f"response body exceeds {_MAX_RESPONSE_BYTES} byte limit",
                            retryable=False,
                        )
                content = bytes(chunks)
            finally:
                await response.aclose()
        except httpx.HTTPStatusError as exc:
            status_code = exc.response.status_code
            raise TransportError(
                self._redact(_redacted_status_message(exc)),
                status_code=status_code,
                retryable=status_code == 429 or status_code >= 500,
            ) from None
        except httpx.HTTPError as exc:
            raise TransportError(
                self._redact(str(exc)),
                retryable=not isinstance(exc, _NON_RETRYABLE_HTTP_ERRORS),
            ) from None
        return content

    def _redact(self, text: str) -> str:
        return str(redact_sensitive(text, api_key=self._api_key))

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._owns_client:
            await self._client.aclose()


def _with_service_key(
    url: str,
    params: dict[str, Any] | None,
    api_key: str | None,
    data_go_kr_host: str = "apis.data.go.kr",
) -> dict[str, Any] | None:
    request_params = dict(params or {})
    parsed_url = httpx.URL(url)
    has_service_key = any(key.lower() == "servicekey" for key in request_params) or any(
        key.lower() == "servicekey" for key in parsed_url.params.keys()
    )
    if api_key and parsed_url.host == data_go_kr_host and not has_service_key:
        request_params["serviceKey"] = api_key
    return request_params or None
