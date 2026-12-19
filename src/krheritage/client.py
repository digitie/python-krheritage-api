from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from types import TracebackType
from typing import Any

import httpx

from krheritage._drift import SchemaDriftMode, validate_schema_drift_mode
from krheritage._ratelimit import AsyncTokenBucket
from krheritage.catalog import EndpointCatalogRow, get_api_catalog_entry
from krheritage.config import HeritageConfig
from krheritage.debug import DebugRun, debug_error, redact_sensitive
from krheritage.exceptions import PayloadParseError
from krheritage.models import HeritageDetail, HeritageSummary
from krheritage.services import EventService, GisService, HeritageDetailService, SearchService
from krheritage.services._payload import (
    _is_html_page,
    clean_html_text,
    heritage_model_mapping,
    result_items,
    unwrap_result,
)
from krheritage.transport import AsyncHttpxTransport, parse_payload

_DEBUG_MODEL_REGISTRY: dict[str, type[HeritageSummary]] = {
    "HeritageSummary": HeritageSummary,
    "HeritageDetail": HeritageDetail,
}


class HeritageClient:
    """국가유산 조회·디버그를 제공하는 native async 클라이언트."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        cache_dir: str | Path | None = None,
        max_rps: float | None = None,
        timeout: float = 30.0,
        rate_limiter: AsyncTokenBucket | None = None,
        session: httpx.AsyncClient | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
        schema_drift: SchemaDriftMode = "raise",
    ) -> None:
        """``http_transport``: 내부 httpx client가 거칠 transport(호출 로그 래퍼 등).
        빌려 쓰므로 ``aclose()``가 닫지 않는다. timeout·redirect는 라이브러리 설정을
        유지하고, 연결 한도·재시도 같은 transport 수준 설정은 호출자 몫이다.
        ``session``과 함께 주면 ``ValueError``.

        ``schema_drift``: 원천 응답의 선언 필드 key가 통째로 사라졌을 때의 처리.

        기본 ``"raise"``는 :class:`~krheritage.exceptions.SchemaDriftError`, ``"warn"``은
        ``krheritage`` logger 경고만 남기고 종전처럼 None 필드로 계속한다.
        """
        self.schema_drift: SchemaDriftMode = validate_schema_drift_mode(schema_drift)
        self.config = HeritageConfig.from_env(
            api_key=api_key,
            cache_dir=cache_dir,
            max_rps=rate_limiter.max_rps if rate_limiter is not None else max_rps,
        )
        self._transport = AsyncHttpxTransport(
            self.config, timeout=timeout, rate_limiter=rate_limiter,
            session=session,
            http_transport=http_transport,
        )
        self.rate_limiter = self._transport.rate_limiter
        self.search = SearchService(
            transport=self._transport,
            base_url=self.config.heritage_base_url,
            api_key=self.config.api_key,
            schema_drift=self.schema_drift,
        )
        self.heritage = HeritageDetailService(search=self.search)
        self.event = EventService(
            transport=self._transport,
            base_url=self.config.heritage_base_url,
            api_key=self.config.api_key,
            schema_drift=self.schema_drift,
        )
        self.gis = GisService(
            transport=self._transport,
            base_url=self.config.gis_base_url,
            api_key=self.config.api_key,
        )
        self.closed = False

    async def __aenter__(self) -> HeritageClient:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._transport.aclose()
        self.closed = True

    async def debug_fetch(
        self,
        entry_id: str,
        params: Mapping[str, Any] | None = None,
        *,
        custom_path: str = "",
    ) -> DebugRun:
        """Run any :mod:`krheritage.catalog` entry and capture full request/response detail.

        This is the single generic entry point the Streamlit debug UI (and
        fixture recording) use to call *any* catalog row — routing is driven
        entirely by fields on the resolved ``EndpointCatalogRow``
        (``base_url_attr``/``path``/``response_format``/``model_hint``/
        ``requires_custom_path``), never by comparing ``entry_id`` strings.
        """

        entry = get_api_catalog_entry(entry_id)
        request_params = dict(params or {})
        input_data = redact_sensitive(
            {"entry_id": entry_id, "params": request_params, "custom_path": custom_path}
        )
        catalog_snapshot = entry.asdict()
        trace: list[str] = [
            f"catalog lookup: {entry.id} ({entry.dataset_name})",
            f"gateway={entry.gateway} path={entry.path}",
        ]

        try:
            url = _resolve_debug_url(entry, self.config, custom_path=custom_path)
        except ValueError as exc:
            trace.append(f"URL resolution failed: {exc}")
            return DebugRun(
                function="debug_fetch",
                input=redact_sensitive(input_data, api_key=self.config.api_key),
                request={},
                response={},
                parsed=None,
                processed=None,
                trace=redact_sensitive(trace, api_key=self.config.api_key),
                error=debug_error(exc, api_key=self.config.api_key),
                catalog=catalog_snapshot,
            )

        outgoing_params = dict(request_params)
        parsed_url = httpx.URL(url)
        if (
            entry.credential_param
            and self.config.api_key
            and parsed_url.host == httpx.URL(self.config.data_go_kr_base_url).host
            and not any(
                key.lower() == entry.credential_param.lower()
                for key in (*outgoing_params.keys(), *parsed_url.params.keys())
            )
        ):
            outgoing_params[entry.credential_param] = self.config.api_key
        request_info = {
            "method": "GET",
            "url": url,
            "params": redact_sensitive(outgoing_params),
        }
        trace.append(f"request URL: {url}")

        try:
            body = await self._transport.get(url, params=outgoing_params or None)
        except Exception as exc:  # transport/rate-limit failures before any response exists
            trace.append(f"request failed: {exc.__class__.__name__}")
            return DebugRun(
                function="debug_fetch",
                input=redact_sensitive(input_data, api_key=self.config.api_key),
                request=redact_sensitive(request_info, api_key=self.config.api_key),
                response={},
                parsed=None,
                processed=None,
                trace=redact_sensitive(trace, api_key=self.config.api_key),
                error=debug_error(exc, api_key=self.config.api_key),
                catalog=catalog_snapshot,
            )
        trace.append(f"response received: {len(body)} bytes")

        if entry.response_format == "html":
            raw_payload: Any = {"html": body.decode("utf-8", errors="replace")}
            response_info = {
                "status_code": 200,
                "headers": {},
                "body": redact_sensitive(raw_payload, api_key=self.config.api_key),
            }
            return DebugRun(
                function="debug_fetch",
                input=redact_sensitive(input_data, api_key=self.config.api_key),
                request=redact_sensitive(request_info, api_key=self.config.api_key),
                response=response_info,
                parsed=redact_sensitive(raw_payload, api_key=self.config.api_key),
                processed=redact_sensitive(raw_payload, api_key=self.config.api_key),
                trace=redact_sensitive(trace, api_key=self.config.api_key),
                catalog=catalog_snapshot,
            )

        try:
            raw_payload = parse_payload(body)
            if _is_html_page(raw_payload):
                raise PayloadParseError(
                    "HTML page instead of an API response", len(body), body.lstrip()[:80]
                )
        except Exception as exc:
            trace.append(f"payload parse failed: {exc.__class__.__name__}")
            return DebugRun(
                function="debug_fetch",
                input=redact_sensitive(input_data, api_key=self.config.api_key),
                request=redact_sensitive(request_info, api_key=self.config.api_key),
                response={"status_code": 200, "headers": {}, "body": None},
                parsed=None,
                processed=None,
                trace=redact_sensitive(trace, api_key=self.config.api_key),
                error=debug_error(exc, api_key=self.config.api_key),
                catalog=catalog_snapshot,
            )
        response_info = {
            "status_code": 200,
            "headers": {},
            "body": redact_sensitive(raw_payload, api_key=self.config.api_key),
        }

        try:
            result = unwrap_result(raw_payload)
        except Exception as exc:
            trace.append(f"provider returned an error envelope: {exc.__class__.__name__}")
            return DebugRun(
                function="debug_fetch",
                input=redact_sensitive(input_data, api_key=self.config.api_key),
                request=redact_sensitive(request_info, api_key=self.config.api_key),
                response=response_info,
                parsed=None,
                processed=None,
                trace=redact_sensitive(trace, api_key=self.config.api_key),
                error=debug_error(exc, api_key=self.config.api_key),
                catalog=catalog_snapshot,
            )

        rows = _debug_rows(result)
        trace.append(f"extracted {len(rows)} row(s)")

        parsed_payload: Any = raw_payload
        validation_errors: list[dict[str, Any]] = []
        model_cls = _DEBUG_MODEL_REGISTRY.get(entry.model_hint or "")
        if model_cls is not None:
            models: list[dict[str, Any]] = []
            for index, row in enumerate(rows):
                try:
                    models.append(_validate_heritage_row(model_cls, row).model_dump(mode="json"))
                except Exception as exc:
                    validation_errors.append(
                        {"row_index": index, **debug_error(exc, api_key=self.config.api_key)}
                    )
            parsed_payload = models
            trace.append(
                f"{entry.model_hint} validation: {len(models)} ok, {len(validation_errors)} failed"
            )

        return DebugRun(
            function="debug_fetch",
            input=redact_sensitive(input_data, api_key=self.config.api_key),
            request=redact_sensitive(request_info, api_key=self.config.api_key),
            response=response_info,
            parsed=redact_sensitive(parsed_payload, api_key=self.config.api_key),
            processed=redact_sensitive(rows, api_key=self.config.api_key),
            trace=redact_sensitive(trace, api_key=self.config.api_key),
            validation_errors=tuple(validation_errors),
            catalog=catalog_snapshot,
        )


def _resolve_debug_url(
    entry: EndpointCatalogRow,
    config: HeritageConfig,
    *,
    custom_path: str,
) -> str:
    """Build a request URL purely from catalog fields (no id comparisons)."""

    if entry.requires_custom_path:
        path = custom_path.strip()
        if not path:
            raise ValueError(f"{entry.id} requires a custom path or URL")
        if path.startswith(("http://", "https://")):
            return path
        return _join_url(config.data_go_kr_base_url, path)
    if entry.base_url_attr == "absolute":
        return entry.path
    base_url = getattr(config, entry.base_url_attr)
    return _join_url(str(base_url), entry.path)


def _join_url(base_url: str, path: str) -> str:
    return f"{base_url.rstrip('/')}/{path.lstrip('/')}"


def _debug_rows(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Extract row dicts from a parsed ``result`` node, uniformly for every entry.

    Mirrors ``SearchService``'s own detail-payload handling: when there is
    exactly one item, scalar fields living at the ``result`` level (e.g. a
    detail endpoint's composite key) are merged into it so nothing gets
    silently dropped.
    """

    items = result_items(result)
    if not items:
        return [dict(result)] if result else []
    if len(items) == 1:
        scalar_fields = {
            key: value
            for key, value in result.items()
            if not isinstance(value, Mapping | list | tuple)
        }
        return [{**scalar_fields, **items[0]}]
    return [dict(item) for item in items]


def _validate_heritage_row(
    model_cls: type[HeritageSummary],
    row: dict[str, Any],
) -> HeritageSummary:
    payload = heritage_model_mapping(row)
    if "content" in payload:
        content = payload.get("content")
        payload["content_html"] = str(content) if content not in (None, "") else None
        payload["content"] = clean_html_text(content)
    return model_cls.model_validate(payload)
