"""원천 형식 변경(schema drift) 감지.

모델은 key가 없으면 조용히 None을 넣는다(필드가 거의 다 선택이다). 원천이 key 이름을
바꾸면 오류 없이 모든 행이 비게 된다(python-krex-api#22 휴게소 표준데이터 사고와 같은
부류). 그래서 endpoint마다 "원천이 보내는 필드 → key 별칭" 표를 서비스 옆에 두고, 응답의
**모든 행에서** 어떤 선언 필드의 별칭이 하나도 없으면 형식 변경으로 본다.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from typing import Literal

from pydantic import BaseModel

from krheritage.exceptions import SchemaDriftError

SchemaDriftMode = Literal["raise", "warn"]
SCHEMA_DRIFT_MODES: tuple[SchemaDriftMode, ...] = ("raise", "warn")

FieldAliases = Mapping[str, tuple[str, ...]]
"""모델 필드 → 원천 key 별칭(대소문자 구분 — pydantic alias와 같은 규칙)."""

_LOGGER = logging.getLogger("krheritage")
_MAX_UNMAPPED_KEYS = 10


def validate_schema_drift_mode(mode: str) -> SchemaDriftMode:
    """``schema_drift`` 인자를 검증한다."""

    if mode not in SCHEMA_DRIFT_MODES:
        raise ValueError(f"schema_drift must be one of {SCHEMA_DRIFT_MODES}, got {mode!r}")
    return mode


def model_aliases(model: type[BaseModel], *fields: str) -> dict[str, tuple[str, ...]]:
    """모델 필드의 pydantic alias(+``populate_by_name``의 필드 이름)를 별칭 표로 만든다."""

    table: dict[str, tuple[str, ...]] = {}
    for name in fields:
        alias = model.model_fields[name].alias
        table[name] = tuple(dict.fromkeys(item for item in (alias, name) if item))
    return table


def check_schema_drift(
    endpoint: str,
    key_sets: Iterable[Iterable[object]],
    schema: FieldAliases,
    *,
    mode: SchemaDriftMode = "raise",
) -> None:
    """한 응답의 행별 key 집합에서 선언 필드의 별칭이 모두 사라졌는지 본다.

    행이 없으면 아무것도 하지 않는다. 값이 빈 key(빈 CDATA 등)는 있는 것으로 본다 —
    키 부재와 값 비어 있음은 다르다. 일부 행에만 key가 없는 것은 정상(희소 필드)이다.
    ``mode="warn"``이면 ``krheritage`` logger에 경고만 남긴다. 메시지에 값은 싣지 않는다.
    """

    keys: dict[str, None] = {}
    rows = 0
    for key_set in key_sets:
        rows += 1
        for key in key_set:
            keys.setdefault(str(key))
    if not rows or not schema:
        return
    missing = {
        field: aliases
        for field, aliases in schema.items()
        if not any(alias in keys for alias in aliases)
    }
    if not missing:
        return
    known = {alias for aliases in schema.values() for alias in aliases}
    unmapped = tuple(key for key in keys if key not in known)[:_MAX_UNMAPPED_KEYS]
    detail = "; ".join(f"{field}<-{list(aliases)}" for field, aliases in missing.items())
    message = (
        f"krheritage {endpoint} schema drift: no key for declared fields ({detail}) "
        f"in any of {rows} rows; unmapped keys={list(unmapped)}"
    )
    if mode == "warn":
        _LOGGER.warning(message)
        return
    raise SchemaDriftError(
        message, endpoint=endpoint, missing_fields=dict(missing), unmapped_keys=unmapped
    )
