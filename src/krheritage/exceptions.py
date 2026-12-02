from __future__ import annotations

from typing import Any


class KrHeritageError(Exception):
    """Base exception for all krheritage errors."""


class ConfigError(KrHeritageError, ValueError):
    """Raised when runtime configuration is invalid."""


class TransportError(KrHeritageError):
    """HTTP 전송이 실패했을 때 상태와 재시도 가능 여부를 전달한다."""

    def __init__(
        self, message: str, *, status_code: int | None = None, retryable: bool = True,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


class RateLimitError(TransportError):
    """Raised when local rate limiting cannot schedule a request."""


class PayloadParseError(KrHeritageError):
    """Raised when a response body cannot be parsed as JSON or XML."""

    def __init__(self, reason: str, length: int, prefix: bytes) -> None:
        super().__init__(reason, length, prefix)
        self.reason = reason
        self.length = length
        self.prefix = prefix

    def __str__(self) -> str:
        return f"{self.reason} (length={self.length}, prefix={self.prefix!r})"


class ApiErrorResponse(KrHeritageError):
    """Raised when a provider returns an explicit error payload."""

    def __init__(self, code: str, message: str, payload: dict[str, Any] | None = None) -> None:
        super().__init__(code, message)
        self.code = code
        self.message = message
        self.payload = payload

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"



class SchemaDriftError(PayloadParseError):
    """원천 응답 형식이 바뀌어 선언된 필드의 key가 응답 전체에서 사라졌을 때의 오류.

    ``missing_fields``는 사라진 모델 필드 → 찾아본 원천 key 별칭, ``unmapped_keys``는
    응답에 있지만 어떤 별칭에도 맞지 않는 key(최대 10개)다. 값은 담지 않는다.
    """

    def __init__(
        self,
        message: str,
        *,
        endpoint: str,
        missing_fields: dict[str, tuple[str, ...]],
        unmapped_keys: tuple[str, ...] = (),
        unverified_fields: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message, 0, b"")
        self.endpoint = endpoint
        self.missing_fields = missing_fields
        self.unmapped_keys = unmapped_keys
        # 사라진 필드 중 실측 없이 명세로만 아는 것(메시지의 ``[미검증]``).
        self.unverified_fields = unverified_fields

    def __str__(self) -> str:
        return self.reason
