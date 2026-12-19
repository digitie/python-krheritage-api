from __future__ import annotations

from krheritage.codes import HeritageDomain, KoglLicense
from krheritage.models import HeritageKey, HeritageSummary, PaginatedResult


def test_heritage_key_computed_fields() -> None:
    key = HeritageKey.model_validate(
        {"ccbaKdcd": "11", "ccbaAsno": "0000010000000", "ccbaCtcd": "11"}
    )

    assert key.natural_key == "11-0000010000000-11"
    assert key.heritage_type is not None
    assert key.heritage_type.korean == "국보"


def test_heritage_key_maps_khs_kdcd_without_formal_cd_collision() -> None:
    # KHS ccbaKdcd 25 is 시도등록문화유산 (not FORMAL_CD 25 국보),
    # and 31 is 문화유산자료 (not FORMAL_CD 31 국가무형유산).
    local_reg = HeritageKey.model_validate({"ccbaKdcd": "25"})
    material = HeritageKey.model_validate({"ccbaKdcd": "31"})
    intangible = HeritageKey.model_validate({"ccbaKdcd": "17"})

    assert local_reg.heritage_type is not None
    assert local_reg.heritage_type.korean == "등록유산"
    assert material.heritage_type is not None
    assert material.heritage_type.korean == "문화유산자료"
    assert intangible.heritage_type is not None
    assert intangible.heritage_type.korean == "국가무형유산"


def test_heritage_key_tolerates_missing_components_in_list_rows() -> None:
    # live 목록의 결측 key row 때문에 목록 파싱은 관대하게 둔다 (#5).
    key = HeritageKey.model_validate({"ccbaKdcd": "25"})

    assert key.is_complete is False
    assert key.ccba_asno is None
    assert key.ccba_ctcd is None
    assert key.heritage_type is not None

    summary = HeritageSummary.model_validate(
        {
            "key": {"ccbaKdcd": None, "ccbaAsno": None, "ccbaCtcd": None},
            "ccbaMnm1": "결측 키 row",
        }
    )

    assert summary.key.is_complete is False
    assert summary.key.heritage_type is None


def test_heritage_summary_aliases_and_domain() -> None:
    summary = HeritageSummary.model_validate(
        {
            "key": {"ccbaKdcd": "16", "ccbaAsno": "0000002", "ccbaCtcd": "35"},
            "ccbaMnm1": "테스트 천연기념물",
            "ccbaCtcdNm": "충청북도",
            "ccsiName": "청주시",
            "longitude": 127.0,
            "latitude": 36.0,
            "license": 3397,
        }
    )

    assert summary.domain is HeritageDomain.NATURAL
    assert summary.address == "충청북도 청주시"
    assert summary.license is KoglLicense.TYPE_AI


def test_paginated_result_iterates() -> None:
    result = PaginatedResult[int](total=2, items=[1, 2])

    assert list(result) == [1, 2]
    assert len(result) == 2
