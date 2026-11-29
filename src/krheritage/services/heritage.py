from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from krheritage.models import HeritageDetail, HeritageImage
from krheritage.services.search import SearchService


@dataclass(slots=True)
class HeritageDetailService:
    """Detail-focused facade over the public search endpoints."""

    search: SearchService

    async def details(
        self,
        ccba_kdcd: str,
        ccba_asno: str,
        ccba_ctcd: str,
    ) -> HeritageDetail:
        return (await self.search.details(ccba_kdcd, ccba_asno, ccba_ctcd))

    async def images(
        self,
        ccba_kdcd: str,
        ccba_asno: str,
        ccba_ctcd: str,
    ) -> tuple[HeritageImage, ...]:
        return await self.search.images(ccba_kdcd, ccba_asno, ccba_ctcd)

    def iter_all_details(
        self,
        *,
        page_size: int = 100,
        max_pages: int | None = None,
        **filters: Any,
    ) -> AsyncIterator[HeritageDetail]:
        return self.search.iter_all_details(
            page_size=page_size,
            max_pages=max_pages,
            **filters,
        )
