from __future__ import annotations

import re
from collections.abc import Mapping
from html import unescape
from typing import Any

from krheritage.debug import redact_sensitive
from krheritage.exceptions import ApiErrorResponse, PayloadParseError
from krheritage.transport import parse_payload
from krheritage.transport.parser import xml_root


def parsed_result(content: bytes, *, api_key: str | None = None) -> Mapping[str, Any]:
    try:
        payload = parse_payload(content)
        if _is_html_page(payload):
            # khs.go.kr는 잘못된 요청에 HTTP 200 HTML 오류 page를 준다. lxml recover가 그것을
            # ``{"html": ...}``로 읽으면 item이 없어 **빈 결과가 성공으로** 나간다(목록 순회가
            # 거기서 끝나고 이미지는 0건). API 응답이 아니라고 실패시킨다.
            raise PayloadParseError(
                "HTML page instead of an API response", len(content), content.lstrip()[:80]
            )
        return unwrap_result(payload)
    except ApiErrorResponse as exc:
        exc.message = redact_sensitive(exc.message, api_key=api_key)
        exc.payload = redact_sensitive(exc.payload, api_key=api_key)
        exc.args = (exc.code, exc.message)
        raise exc from None
    except PayloadParseError as exc:
        exc.reason = redact_sensitive(exc.reason, api_key=api_key)
        exc.prefix = redact_sensitive(exc.prefix, api_key=api_key)
        exc.args = (exc.reason, exc.length, exc.prefix)
        raise exc from None


def unwrap_result(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    """Raise on a provider error envelope, then return the unwrapped root node.

    Split out from :func:`parsed_result` so callers that already hold a
    parsed payload (e.g. the debug UI's raw-response inspector) can reuse
    the same error-envelope check without re-parsing the response bytes.
    """

    _raise_for_error_envelope(payload)
    if "result" in payload:
        result: Any = payload["result"]
    elif len(payload) == 1:
        root_key, root_value = next(iter(payload.items()))
        local_name = str(root_key).rsplit("}", 1)[-1].lower()
        result = root_value if local_name in {"result", "response"} else payload
    else:
        result = payload
    return result if isinstance(result, Mapping) else {"items": result}


def _raise_for_error_envelope(payload: Mapping[str, Any]) -> None:
    candidates = [payload]
    if len(payload) == 1:
        nested = next(iter(payload.values()))
        if isinstance(nested, Mapping):
            candidates.append(nested)
    for node in candidates:
        header = node.get("cmmMsgHeader")
        if isinstance(header, Mapping) and header.get("returnAuthMsg"):
            code = str(header.get("returnReasonCode") or header["returnAuthMsg"])
            message = str(header.get("errMsg") or header["returnAuthMsg"])
            raise ApiErrorResponse(code=code, message=message, payload=dict(payload))
        message_obj = node.get("message")
        if isinstance(message_obj, Mapping) and _is_error_code(message_obj.get("code")):
            code = str(message_obj.get("code"))
            message = str(
                message_obj.get("text")
                or message_obj.get("msg")
                or message_obj.get("message")
                or code
            )
            raise ApiErrorResponse(code=code, message=message, payload=dict(payload))


def _is_html_page(payload: Mapping[str, Any]) -> bool:
    if len(payload) != 1:
        return False
    # XHTML은 lxml이 root tag를 ``{http://www.w3.org/1999/xhtml}html``로 준다 — namespace를 뗀다.
    tag = str(next(iter(payload))).strip()
    return tag.rsplit("}", 1)[-1].lower() == "html"


def _is_error_code(code: Any) -> bool:
    try:
        return int(str(code).strip()) >= 400
    except (TypeError, ValueError):
        return False


def result_items(result: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    value = (
        result.get("item")
        or result.get("items")
        or result.get("list")
        or result.get("data")
        or result.get("row")
        or result.get("spca")
    )
    if value is None:
        return []
    if isinstance(value, Mapping):
        return [value]
    if isinstance(value, list | tuple):
        return [item for item in value if isinstance(item, Mapping)]
    return []


_IMAGE_ROW_TAGS = frozenset({"sn", "imageNuri", "imageUrl", "ccimDesc"})


def image_item_tags(content: bytes) -> list[set[str]]:
    """``SearchImageOpenapi`` 응답의 ``<item>``마다 직계 자식 tag 집합(형식 변경 검사용).

    :func:`image_rows`는 아는 tag만 모으므로 이름이 바뀐 tag가 보이지 않는다.
    """

    if _is_json_body(content):
        return []
    root = xml_root(content)
    return [
        {child.tag for child in item if isinstance(child.tag, str)} for item in root.iter("item")
    ]


def image_rows(content: bytes) -> list[dict[str, str]]:
    """Rebuild ``SearchImageOpenapi`` rows from XML document order.

    Every ``<item>`` is read child by child. Only the image tags
    (``sn``/``imageNuri``/``imageUrl``/``ccimDesc``) count; a tag that is
    already present in the current row closes it and opens the next one. That
    handles both the live shape (all images as repeated runs inside one
    ``<item>``) and one image per ``<item>``. A JSON body has no document order
    to recover and yields no rows.
    """

    if _is_json_body(content):
        return []
    root = xml_root(content)
    rows: list[dict[str, str]] = []
    for item in root.iter("item"):
        row: dict[str, str] = {}
        for child in item:
            tag = child.tag
            if not isinstance(tag, str) or tag not in _IMAGE_ROW_TAGS:
                continue
            if tag in row:
                rows.append(row)
                row = {}
            row[tag] = (child.text or "").strip()
        if row:
            rows.append(row)
    return rows


def _is_json_body(content: bytes) -> bool:
    stripped = content.removeprefix(b"\xef\xbb\xbf").lstrip()
    return stripped.startswith((b"{", b"["))


def int_value(value: Any, default: int = 0) -> int:
    if value in (None, ""):
        return default
    try:
        return int(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return default


def clean_html_text(value: Any) -> str | None:
    if value in (None, ""):
        return None
    text = str(value)
    text = re.sub(r"<\s*br\s*/?\s*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = unescape(text).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() or None


def heritage_model_mapping(raw: Mapping[str, Any]) -> dict[str, Any]:
    mapped = dict(raw)
    mapped.setdefault(
        "key",
        {
            "ccbaKdcd": raw.get("ccbaKdcd") or raw.get("ccba_kdcd"),
            "ccbaAsno": raw.get("ccbaAsno") or raw.get("ccba_asno"),
            "ccbaCtcd": raw.get("ccbaCtcd") or raw.get("ccba_ctcd"),
        },
    )
    return mapped
