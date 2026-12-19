"""공개 native async 클라이언트에서 실제 목록·상세·이미지·행사·GIS·디버그를 검증한다."""

from __future__ import annotations

import os

import pytest

from krheritage import HeritageClient
from krheritage.codes import HeritageDomain, HeritageType

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.getenv("KHERITAGE_RUN_LIVE") != "1", reason="live opt-in required"),
]


async def test_live_public_async_client_list_detail_images_and_debug() -> None:
    async with HeritageClient(max_rps=2) as client:
        page = await client.search.list(page_size=1, ccba_kdcd="11")
        assert page.total > 100
        assert page.items
        summary = page.items[0]
        assert summary.key.heritage_type is HeritageType.NATIONAL_TREASURE
        assert summary.domain is HeritageDomain.CULTURAL
        assert summary.key.ccba_kdcd is not None
        assert summary.key.ccba_asno is not None
        assert summary.key.ccba_ctcd is not None

        detail = await client.heritage.details(
            summary.key.ccba_kdcd, summary.key.ccba_asno, summary.key.ccba_ctcd
        )
        assert detail.key == summary.key
        assert detail.name_ko == summary.name_ko

        images = await client.heritage.images(
            summary.key.ccba_kdcd, summary.key.ccba_asno, summary.key.ccba_ctcd
        )
        assert len(images) >= 1
        assert images[0].image_url.startswith("http")

        run = await client.debug_fetch("khs-search-list", {"pageUnit": "1", "pageIndex": "1"})
        assert run.error is None
        assert run.processed


async def test_live_search_iter_pages_and_voice_debug() -> None:
    async with HeritageClient(max_rps=2) as client:
        pages = [page async for page in client.search.iter_pages(page_size=2, max_pages=2)]
        assert len(pages) == 2
        assert all(len(page.items) == 2 for page in pages)

        voice_run = await client.debug_fetch(
            "khs-voice",
            {
                "ccbaKdcd": "11",
                "ccbaAsno": "0000010000000",
                "ccbaCtcd": "11",
                "ccbaGbn": "kr",
            },
        )
        assert voice_run.error is None


async def test_live_event_by_month() -> None:
    async with HeritageClient(max_rps=2) as client:
        events = await client.event.by_month(year=2026, month=10)
        assert len(events) >= 1
        assert events[0].sn is not None
        assert events[0].display_title


async def test_live_gis_spca() -> None:
    async with HeritageClient(max_rps=2) as client:
        collection = await client.gis.spca(ccba_kdcd="11")
        assert len(collection.features) >= 1
        assert "ccbaMnm" in collection.features[0].properties
