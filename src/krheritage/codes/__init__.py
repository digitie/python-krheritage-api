from __future__ import annotations

from krheritage.codes.area import CityCode
from krheritage.codes.district import Seoul
from krheritage.codes.domain import TYPE_TO_DOMAIN, HeritageDomain, domain_for_type
from krheritage.codes.heritage_type import (
    KHS_KDCD_TO_HERITAGE_TYPE,
    HeritageType,
    heritage_type_from_kdcd,
)
from krheritage.codes.lang import Lang
from krheritage.codes.license import KoglLicense

__all__ = [
    "KHS_KDCD_TO_HERITAGE_TYPE",
    "TYPE_TO_DOMAIN",
    "CityCode",
    "HeritageDomain",
    "HeritageType",
    "KoglLicense",
    "Lang",
    "Seoul",
    "domain_for_type",
    "heritage_type_from_kdcd",
]

