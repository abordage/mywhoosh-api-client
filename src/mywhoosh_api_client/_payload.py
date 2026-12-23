"""Shared JSON helpers. Response values stay out of error text."""

from __future__ import annotations

import json
import math
from typing import TYPE_CHECKING

from mywhoosh_api_client._errors import ResponseError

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
