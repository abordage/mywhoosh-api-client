"""Shared JSON helpers. Response values stay out of error text."""

from __future__ import annotations

import json
import math
from typing import TYPE_CHECKING

from mywhoosh_api_client._errors import (
    AuthenticationError,
    RequestRefusedError,
    ResponseError,
    TokenRejectedError,
    WriteOutcomeUnknownError,
)

if TYPE_CHECKING:
    from pydantic import ValidationError


def json_object(content: bytes, kind: str) -> dict[str, object]:
    """Parse one JSON object or raise ``ResponseError``."""
    payload: object | None = None
    invalid = False
    try:
        payload = json.loads(content)
    except (ValueError, RecursionError):
        invalid = True
    if invalid:
        raise ResponseError(f"{kind} response is not JSON") from None
    if not isinstance(payload, dict):
        raise ResponseError(f"{kind} response is not an object")
    return payload


def incomplete_message(
    kind: str,
    exc: ValidationError,
    *,
    location_prefix: str | None = None,
) -> str:
    """Return a model error without field values."""
    details: list[str] = []
    for error in exc.errors():
        loc = ".".join(str(part) for part in error.get("loc", ()))
        error_kind = str(error.get("type", "invalid"))
        if location_prefix is None:
            details.append(f"{loc}:{error_kind}" if loc else error_kind)
            continue
        suffix = f"{loc}:{error_kind}" if loc else error_kind
        details.append(f"{location_prefix}.{suffix}")
    if not details:
        return f"{kind} response is incomplete"
    return f"{kind} response is incomplete: " + ", ".join(details)


def int_code(payload: dict[str, object]) -> int | None:
    """Return an integer ``code`` field, ignoring booleans."""
    code = payload.get("code")
    if isinstance(code, int) and not isinstance(code, bool):
        return code
    return None


def _refused(kind: str, code: int | None) -> RequestRefusedError:
    if code is None:
        return RequestRefusedError(f"{kind} response failed", code=None)
    return RequestRefusedError(f"{kind} response failed with code {code}", code=code)


def checked_envelope(payload: dict[str, object], kind: str) -> dict[str, object]:
    """Reject a failed envelope. A body code 401 means the token was rejected."""
    code = int_code(payload)
    if code == 401:
        raise TokenRejectedError(AuthenticationError("token was rejected")) from None
    if (
        payload.get("error") is True
        or payload.get("status") is False
        or (code is not None and code != 200)
    ):
        raise _refused(kind, code)
    return payload


def write_json_object(content: bytes, kind: str) -> dict[str, object]:
    """Parse a write response body or report that the write outcome is unknown."""
    try:
        return json_object(content, kind)
    except ResponseError as exc:
        raise WriteOutcomeUnknownError("write outcome is unknown") from exc


def checked_write_envelope(payload: dict[str, object], kind: str) -> dict[str, object]:
    """Reject a failed write envelope.

    A body code 401 means the token was rejected. A body code 400-499 is an
    explicit refusal. ``error`` true, ``status`` false or any other failed
    envelope leaves the write outcome unknown.
    """
    code = int_code(payload)
    if code == 401:
        raise TokenRejectedError(AuthenticationError("token was rejected")) from None
    if code is not None and 400 <= code <= 499:
        raise _refused(kind, code)
    if (
        payload.get("error") is True
        or payload.get("status") is False
        or (code is not None and code != 200)
    ):
        raise WriteOutcomeUnknownError("write outcome is unknown") from _refused(kind, code)
    return payload


def optional_text(value: object, field: str, kind: str) -> str | None:
    """Return a string field, or ``None`` when it is missing or empty."""
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ResponseError(f"{kind} response is incomplete: {field}")
    return value


def optional_number(value: object, field: str, kind: str) -> float | None:
    """Return a finite non-negative number, or ``None`` when it is missing."""
    if value is None:
        return None
    number = finite_number(value)
    if number is None:
        raise ResponseError(f"{kind} response is incomplete: {field}")
    return number


def finite_number(value: object) -> float | None:
    """Return a finite non-negative number, or ``None`` if the value is unusable."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    if not math.isfinite(number) or number < 0:
        return None
    return number
