"""HTTP retry policy. Callers pass relative paths only."""

from __future__ import annotations

import logging
import re
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from enum import StrEnum
from importlib.metadata import version
from typing import TYPE_CHECKING

import httpx

from mywhoosh_api_client._errors import (
    APIError,
    RateLimitError,
    TransportError,
    WriteOutcomeUnknownError,
)

if TYPE_CHECKING:
    from collections.abc import Callable

logger = logging.getLogger("mywhoosh_api_client")

DEFAULT_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
MAX_ATTEMPTS = 3
MAX_RETRY_WAIT_SECONDS = 60.0
BACKOFF_BASE_SECONDS = 0.5
ALLOWED_HOSTS = frozenset(
    {
        "services.mywhoosh.com",
        "service14.mywhoosh.com",
        "service20.mywhoosh.com",
        "coaching.mywhoosh.com",
    }
)


class RetryPolicy(StrEnum):
    """Retry rule for one operation. The HTTP method does not choose it."""

    READ = "read"
    RATE_LIMIT_ONLY = "rate_limit_only"
    WRITE = "write"


_WRITE_NOT_SENT = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.PoolTimeout,
    httpx.ProxyError,
)


_UA_PART = r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+"
_UA_COMMENT = r"[\x20-\x27\x2A-\x5B\x5D-\x7E]+"
_PREFIX_RE = re.compile(rf"^{_UA_PART}/{_UA_PART}(?: \({_UA_COMMENT}\))?$")
_PREFIX_ERROR = (
    'user_agent_prefix must look like "my-app/1.0" or '
    '"my-app/1.0 (+https://example.com/contact)"; '
    "spaces are not allowed in the name or version"
)


def validate_user_agent_prefix(prefix: str) -> None:
    """Reject a prefix that is not ``name/version`` with an optional comment."""
    if _PREFIX_RE.fullmatch(prefix) is None:
        raise ValueError(_PREFIX_ERROR)


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _now() -> datetime:
    return datetime.now(UTC)


def _user_agent(prefix: str | None = None) -> str:
    library = (
        f"mywhoosh-api-client/{version('mywhoosh-api-client')} "
        "(+https://github.com/abordage/mywhoosh-api-client)"
    )
    if prefix is None:
        return library
    return f"{prefix} {library}"


def _log_path(url: str) -> str:
    path = url.split("?", 1)[0]
    if path == "":
        return "/"
    if path.startswith("/v1/task/") and path not in {
        "/v1/task/date-range-task-list",
        "/v1/task/create",
    }:
        return "/v1/task/{id}"
    return path


def _relative_url(base_url: str, url: str) -> httpx.URL:
    parsed = httpx.URL(url)
    if parsed.is_absolute_url or parsed.scheme or url.startswith("//"):
        raise ValueError("url must be a relative path")
    base = httpx.URL(base_url)
    if base.scheme != "https" or base.host not in ALLOWED_HOSTS:
        raise ValueError("url must stay on the client host")
    target = base.join(url)
    if target.host != base.host or target.scheme != base.scheme:
        raise ValueError("url must stay on the client host")
    return target


def _backoff(attempt: int) -> float:
    return float(BACKOFF_BASE_SECONDS * (2 ** (attempt - 1)))


def _parse_retry_after(value: str | None) -> float | None:
    if value is None:
        return None
    stripped = value.strip()
    if stripped.isascii() and stripped.isdigit():
        return float(stripped)
    try:
        when = parsedate_to_datetime(stripped)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max((when - _now()).total_seconds(), 0.0)


def send(
    http: httpx.Client,
    *,
    method: str,
    base_url: str,
    url: str,
    headers: dict[str, str],
    json: object | None,
    timeout: httpx.Timeout | float,
    user_agent_prefix: str | None = None,
    retry: RetryPolicy,
    data: dict[str, str] | None = None,
    files: dict[str, tuple[str, bytes, str]] | None = None,
    accept_error: Callable[[int, bytes], bool] | None = None,
) -> httpx.Response:
    """Send one logical request, retrying only when the policy allows it."""
    method = method.upper()
    retry_unavailable = retry is RetryPolicy.READ
    attempts = 1 if retry is RetryPolicy.WRITE else MAX_ATTEMPTS
    target = _relative_url(base_url, url)
    request_headers = dict(headers)
    request_headers["User-Agent"] = _user_agent(user_agent_prefix)
    path = _log_path(url)
    waited = 0.0
    for attempt in range(1, attempts + 1):
        logger.debug("request %s %s attempt %s", method, path, attempt)
        response: httpx.Response | None = None
        failure = "request failed"
        retry_after: float | None = None
        retryable = False
        write_unknown: TransportError | None = None
        try:
            response = http.request(
                method,
                target,
                headers=request_headers,
                json=json,
                data=data,
                files=files,
                timeout=timeout,
                follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            logger.debug("request failed: %s", type(exc).__name__)
            if isinstance(exc, httpx.TimeoutException):
                failure = "request timed out"
            elif isinstance(exc, httpx.TransportError):
                failure = "connection failed"
            if retry is RetryPolicy.WRITE and not isinstance(exc, _WRITE_NOT_SENT):
                write_unknown = TransportError(failure)
            elif isinstance(exc, httpx.TimeoutException | httpx.TransportError):
                retryable = retry_unavailable
        else:
            logger.debug("response %s %s status %s", method, path, response.status_code)
            retry_after = _parse_retry_after(response.headers.get("Retry-After"))
            retryable = retry is not RetryPolicy.WRITE and (
                response.status_code == 429 or (response.status_code == 503 and retry_unavailable)
            )
            if not (retryable and attempt < attempts):
                if response.status_code == 429:
                    raise RateLimitError(
                        "rate limited",
                        status_code=429,
                        retry_after=retry_after,
                    )
                if response.status_code >= 300:
                    if accept_error is not None and accept_error(
                        response.status_code, response.content
                    ):
                        return response
                    error = APIError(
                        f"request failed with status {response.status_code}",
                        status_code=response.status_code,
                    )
                    if retry is RetryPolicy.WRITE and response.status_code >= 500:
                        raise WriteOutcomeUnknownError("write outcome is unknown") from error
                    raise error
                return response
        if write_unknown is not None:
            raise WriteOutcomeUnknownError("write outcome is unknown") from write_unknown
        if retryable and attempt < attempts:
            delay = retry_after if retry_after is not None else _backoff(attempt)
            if waited + delay > MAX_RETRY_WAIT_SECONDS:
                if response is None:
                    raise TransportError("retry wait exceeds limit")
                raise RateLimitError(
                    "retry wait exceeds limit",
                    status_code=response.status_code,
                    retry_after=delay,
                )
            if delay > 0:
                _sleep(delay)
            waited += delay
            continue
        raise TransportError(failure)
    raise TransportError("request failed")
