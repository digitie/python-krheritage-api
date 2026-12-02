from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from krheritage._drift import (
    FieldAliases,
    SchemaDriftMode,
    check_schema_drift,
    live,
    model_aliases,
)
from krheritage.models import HeritageDetail, HeritageImage, HeritageSummary, PaginatedResult
from krheritage.services._payload import (
    clean_html_text,
    heritage_model_mapping,
    image_item_tags,
    image_rows,
    int_value,
    parsed_result,
    result_items,
)
from krheritage.transport import Transport

logger = logging.getLogger(__name__)

# 원천이 보내는 필드 → key 별칭(모델 alias에서 만든다 — 파서와 같은 표). 2026-12-02 live
# 응답(국보·사적·천연기념물 목록 각 30행, 상세 5건, 숭례문 이미지 28건)으로 맞췄다.
_KEY_FIELDS: dict[str, tuple[str, ...]] = {
    # heritage_model_mapping이 camelCase·snake_case를 둘 다 읽는다.
    "key.ccba_kdcd": ("ccbaKdcd", "ccba_kdcd"),
    "key.ccba_asno": ("ccbaAsno", "ccba_asno"),
    "key.ccba_ctcd": ("ccbaCtcd", "ccba_ctcd"),
}
_LIST_FIELDS: dict[str, tuple[str, ...]] = {
    **_KEY_FIELDS,
    # imageUrl은 목록에 오지 않는다(상세에만). license는 원천 필드가 아니다.
    **model_aliases(
        HeritageSummary,
        "name_ko",
        "name_en",
        "category",
        "region",
        "sigungu",
        "owner",
        "longitude",
        "latitude",
    ),
}
LIST_SCHEMA: FieldAliases = live(_LIST_FIELDS)
DETAIL_SCHEMA: FieldAliases = live(
    {
        **_LIST_FIELDS,
        **model_aliases(
            HeritageDetail, "image_url", "quantity", "designated_at", "location_text", "content"
        ),
    }
)
IMAGE_SCHEMA: FieldAliases = live(
    model_aliases(HeritageImage, "sn", "image_url", "image_nuri", "description")
)


@dataclass(slots=True)
class SearchService:
    """Public 국가유산 search/detail service."""

    transport: Transport
    base_url: str
    api_key: str | None = field(default=None, repr=False)
    schema_drift: SchemaDriftMode = "raise"

    async def list(
        self,
        *,
        page_size: int = 100,
        page: int = 1,
        ccba_kdcd: str | None = None,
        ccba_ctcd: str | None = None,
        ccba_asno: str | None = None,
        st_ccba_asdt: str | int | None = None,
        st_ccba_aedt: str | int | None = None,
        ccba_cndt: str | int | None = None,
        ccba_mnm1: str | None = None,
    ) -> PaginatedResult[HeritageSummary]:
        params = _without_none(
            {
                "pageUnit": page_size,
                "pageIndex": page,
                "ccbaKdcd": ccba_kdcd,
                "ccbaCtcd": ccba_ctcd,
                "ccbaAsno": ccba_asno,
                "stCcbaAsdt": st_ccba_asdt,
                "stCcbaAedt": st_ccba_aedt,
                "ccbaCndt": ccba_cndt,
                "ccbaMnm1": ccba_mnm1,
            }
        )
        result = parsed_result(
            await self.transport.get(f"{self.base_url}/SearchKindOpenapiList.do", params=params),
            api_key=self.api_key,
        )
        rows = result_items(result)
        check_schema_drift(
            "SearchKindOpenapiList", rows, LIST_SCHEMA, mode=self.schema_drift
        )
        items = [HeritageSummary.model_validate(heritage_model_mapping(item)) for item in rows]
        return PaginatedResult[HeritageSummary](
            total=int_value(result.get("totalCnt"), len(items)),
            page=int_value(result.get("pageIndex"), page),
            size=int_value(result.get("pageUnit"), page_size),
            items=items,
        )

    async def details(
        self,
        ccba_kdcd: str,
        ccba_asno: str,
        ccba_ctcd: str,
    ) -> HeritageDetail:
        params = {
            "ccbaKdcd": ccba_kdcd,
            "ccbaAsno": ccba_asno,
            "ccbaCtcd": ccba_ctcd,
        }
        result = parsed_result(
            await self.transport.get(f"{self.base_url}/SearchKindOpenapiDt.do", params=params),
            api_key=self.api_key,
        )
        raw = _first_item_or_result(result)
        check_schema_drift("SearchKindOpenapiDt", [raw], DETAIL_SCHEMA, mode=self.schema_drift)
        mapped = heritage_model_mapping(raw)
        content = raw.get("content")
        # content_html is the provider's raw, unsanitized HTML — callers must
        # sanitize it (e.g. with bleach) before rendering; never inject it
        # directly into a page (XSS risk).
        mapped["content_html"] = str(content) if content not in (None, "") else None
        mapped["content"] = clean_html_text(content)
        return HeritageDetail.model_validate(mapped)

    async def images(
        self,
        ccba_kdcd: str,
        ccba_asno: str,
        ccba_ctcd: str,
    ) -> tuple[HeritageImage, ...]:
        """Image list of one heritage record (``SearchImageOpenapi.do``), in response order.

        The live response nests every image inside one ``<item>`` as repeated
        ``sn``/``imageNuri``/``imageUrl``/``ccimDesc`` runs, so a tag-grouping
        parse would only give parallel lists. Rows are rebuilt from document
        order instead: a tag that repeats inside the current row starts the next
        row, which keeps a row intact even when one of its tags is missing.
        Rows without ``imageUrl`` are dropped.
        """
        params = {
            "ccbaKdcd": ccba_kdcd,
            "ccbaAsno": ccba_asno,
            "ccbaCtcd": ccba_ctcd,
        }
        content = await self.transport.get(f"{self.base_url}/SearchImageOpenapi.do", params=params)
        # Error envelopes raise here exactly like the other endpoints.
        parsed_result(content, api_key=self.api_key)
        # Rows without imageUrl are dropped below, so a renamed tag would silently
        # yield no images -- check the raw item tags first.
        check_schema_drift(
            "SearchImageOpenapi", image_item_tags(content), IMAGE_SCHEMA, mode=self.schema_drift
        )
        return tuple(
            HeritageImage.model_validate(row)
            for row in image_rows(content)
            if (row.get("imageUrl") or "").strip()
        )

    async def iter_pages(
        self,
        *,
        page_size: int = 100,
        max_pages: int | None = None,
        **filters: Any,
    ) -> AsyncIterator[PaginatedResult[HeritageSummary]]:
        """Page through ``list`` until the stream ends.

        The declared ``total`` ends the walk, and it is counted in *pages*,
        not in rows. A short page does not end it: a full upstream page that
        lost rows to row-level validation comes back short too, and stopping
        there truncates the caller's data without ever raising. Counting
        pages stays exact even when rows are dropped.

        With no trustworthy total we keep paging and let an empty page end
        it -- one extra request at the tail is the price of not guessing.
        """
        page = 1
        while True:
            result = await self.list(page_size=page_size, page=page, **filters)
            if not result.items:
                return
            yield result
            if max_pages is not None and page >= max_pages:
                return
            if page_size > 0 and result.total:
                total_pages = (result.total + page_size - 1) // page_size
                if page >= total_pages:
                    return
            page += 1

    async def iter_all_details(
        self,
        *,
        page_size: int = 100,
        max_pages: int | None = None,
        **filters: Any,
    ) -> AsyncIterator[HeritageDetail]:
        accepted_filters = {
            key: filters[key]
            for key in (
                "ccba_kdcd",
                "ccba_ctcd",
                "ccba_asno",
                "st_ccba_asdt",
                "st_ccba_aedt",
                "ccba_cndt",
                "ccba_mnm1",
            )
            if key in filters
        }
        async for page in self.iter_pages(
            page_size=page_size,
            max_pages=max_pages,
            **accepted_filters,
        ):
            for summary in page.items:
                ccba_kdcd = summary.key.ccba_kdcd
                ccba_asno = summary.key.ccba_asno
                ccba_ctcd = summary.key.ccba_ctcd
                if not ccba_kdcd or not ccba_asno or not ccba_ctcd:
                    # detail 조회는 복합키 3요소가 모두 있어야 가능하다 — 결측
                    # row는 조용히 버리지 않고 식별 정보와 함께 경고를 남긴다.
                    logger.warning(
                        "Skipping heritage list row without a complete composite key: "
                        "ccbaKdcd=%r, ccbaAsno=%r, ccbaCtcd=%r, ccbaMnm1=%r (page=%s)",
                        ccba_kdcd,
                        ccba_asno,
                        ccba_ctcd,
                        summary.name_ko,
                        page.page,
                    )
                    continue
                yield (await self.details(ccba_kdcd, ccba_asno, ccba_ctcd))


def _first_item_or_result(result: Mapping[str, Any]) -> dict[str, Any]:
    items = result_items(result)
    if not items:
        return dict(result)
    # live SearchKindOpenapiDt 응답은 복합키(ccbaKdcd/ccbaAsno/ccbaCtcd)와
    # longitude/latitude를 <result> 레벨에만 두고 본문은 <item>에 중첩하므로,
    # result 레벨 leaf 필드를 먼저 깔고 item 필드로 덮어쓴다.
    merged: dict[str, Any] = {
        key: value for key, value in result.items() if not isinstance(value, Mapping | list | tuple)
    }
    merged.update(items[0])
    return merged


def _without_none(values: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in values.items() if value is not None}
