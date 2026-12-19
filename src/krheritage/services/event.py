from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any

from krheritage._drift import (
    FieldAliases,
    SchemaDriftMode,
    check_schema_drift,
    live,
    model_aliases,
)
from krheritage.models import HeritageEvent, PaginatedResult
from krheritage.services._payload import int_value, parsed_result, result_items
from krheritage.transport import Transport

# 원천이 보내는 필드 → key 별칭(모델 alias). 2026-10·2026-12 live 응답 전 행에 16개 key가
# 다 왔다. ``subTitle2``는 오지 않는다(선언 제외). title·address는 파생, 좌표는 원천에 없다.
EVENT_SCHEMA: FieldAliases = live({
    **model_aliases(
        HeritageEvent,
        "sn",
        "site_code",
        "contents",
        "starts_on",
        "ends_on",
        "group_name",
        "tel_name",
        "place",
        "url",
        "target_audience",
        "fee",
        "main_image",
        "sido",
        "gugun",
        "schedule_text",
    ),
    # _event_mapping이 subTitle1을 subTitle로 옮긴다.
    "sub_title": ("subTitle", "subTitle1", "sub_title"),
})


@dataclass(slots=True)
class EventService:
    """Public 국가유산 event service."""

    transport: Transport
    base_url: str
    api_key: str | None = field(default=None, repr=False)
    schema_drift: SchemaDriftMode = "raise"

    async def by_month(self, *, year: int, month: int) -> tuple[HeritageEvent, ...]:
        if year < 1:
            raise ValueError(f"year must be >= 1, got {year!r}")
        if not (1 <= month <= 12):
            raise ValueError(f"month must be between 1 and 12, got {month!r}")
        params = {
            "searchYear": f"{year:04d}",
            "searchMonth": f"{month:02d}",
        }
        result = parsed_result(
            await self.transport.get(
                f"{self.base_url}/openapi/selectEventListOpenapi.do",
                params=params,
            ),
            api_key=self.api_key,
        )
        rows = result_items(result)
        check_schema_drift("selectEventListOpenapi", rows, EVENT_SCHEMA, mode=self.schema_drift)
        return tuple(HeritageEvent.model_validate(_event_mapping(item)) for item in rows)

    async def list(self, *, year: int, month: int) -> PaginatedResult[HeritageEvent]:
        items = list(await self.by_month(year=year, month=month))
        return PaginatedResult[HeritageEvent](
            total=len(items),
            page=1,
            size=len(items) or 1,
            items=items,
        )

    async def iter_months(
        self,
        *,
        search_year: int | str | None = None,
        search_month: int | str | None = None,
        months_back: int | str = 1,
        months_ahead: int | str = 12,
        today: date | None = None,
        **_unused: Any,
    ) -> AsyncIterator[HeritageEvent]:
        anchor = today or _kst_today()
        if search_year is not None or search_month is not None:
            year = _parse_int_arg("search_year", search_year, anchor.year)
            month = _parse_int_arg("search_month", search_month, anchor.month)
            for item in await self.by_month(year=year, month=month):
                yield item
            return

        start = _month_offset(anchor.year, anchor.month, -int_value(months_back, 1))
        total_months = int_value(months_back, 1) + int_value(months_ahead, 12) + 1
        for offset in range(total_months):
            year, month = _month_offset(start[0], start[1], offset)
            for item in await self.by_month(year=year, month=month):
                yield item


_KST = timezone(timedelta(hours=9))


def _kst_today() -> date:
    return datetime.now(_KST).date()


def _parse_int_arg(name: str, value: int | str | None, default: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        raise ValueError(f"{name} must be an integer, got {value!r}")
    try:
        return int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid {name}: {value!r}") from exc


def _event_mapping(raw: Mapping[str, Any]) -> dict[str, Any]:
    mapped = dict(raw)
    if "subTitle" not in mapped and "subTitle1" in mapped:
        mapped["subTitle"] = mapped.get("subTitle1")
    if "title" not in mapped:
        mapped["title"] = mapped.get("subTitle") or mapped.get("subTitle1")
    # 원천 payload를 보존한다 (intangible/legacy/research 모델과 동일 컨벤션 —
    # 다운스트림 source_records.raw_data 적재용).
    mapped["raw"] = dict(raw)
    return mapped


def _month_offset(year: int, month: int, offset: int) -> tuple[int, int]:
    zero_based = (year * 12) + (month - 1) + offset
    return zero_based // 12, (zero_based % 12) + 1
