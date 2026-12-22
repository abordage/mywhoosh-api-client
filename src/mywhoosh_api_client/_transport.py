"""HTTP retry policy. Callers pass relative paths only."""

from __future__ import annotations

import logging
import re
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from importlib.metadata import version

import httpx

from mywhoosh_api_client._errors import APIError, RateLimitError, TransportError

logger = logging.getLogger("mywhoosh_api_client")

DEFAULT_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
MAX_ATTEMPTS = 3
MAX_RETRY_WAIT_SECONDS = 60.0
BACKOFF_BASE_SECONDS = 0.5
RETRY_ON_UNAVAILABLE = frozenset({"GET", "PUT", "DELETE"})
ALLOWED_HOSTS = frozenset({"services.mywhoosh.com", "service14.mywhoosh.com"})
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


class _RetryLimitError(Exception):
    def __init__(self, retry_after: float | None) -> None:
        super().__init__("retry wait exceeds limit")
        self.retry_after = retry_after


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


def _pause(attempt: int, retry_after: float | None, waited: float) -> float:
    delay = retry_after if retry_after is not None else _backoff(attempt)
    if delay > MAX_RETRY_WAIT_SECONDS or waited + delay > MAX_RETRY_WAIT_SECONDS:
        raise _RetryLimitError(retry_after if retry_after is not None else delay)
    if delay > 0:
        _sleep(delay)
    return waited + delay


def send(
    http: httpx.Client,
    *,
    method: str,
    base_url: str,
    url: str,
    headers: dict[str, str],
    content: bytes | str | None,
    json: object | None,
    timeout: httpx.Timeout | float,
    user_agent_prefix: str | None = None,
    retry_read: bool = False,
) -> httpx.Response:
    """Send one logical request, retrying only when the policy allows it."""
    method = method.upper()
    retry_unavailable = method in RETRY_ON_UNAVAILABLE or retry_read
    target = _relative_url(base_url, url)
    request_headers = dict(headers)
    request_headers["User-Agent"] = _user_agent(user_agent_prefix)
    path = _log_path(url)
    waited = 0.0
    for attempt in range(1, MAX_ATTEMPTS + 1):
        logger.debug("request %s %s attempt %s", method, path, attempt)
        transport_failure = "request failed"
        should_retry = False
        try:
            response = http.request(
                method,
                target,
                headers=request_headers,
                content=content,
                json=json,
                timeout=timeout,
                follow_redirects=False,
            )
        except httpx.TimeoutException:
            if retry_unavailable and attempt < MAX_ATTEMPTS:
                should_retry = True
            else:
                transport_failure = "request timed out"
        except httpx.TransportError:
            if retry_unavailable and attempt < MAX_ATTEMPTS:
                should_retry = True
            else:
                transport_failure = "connection failed"
        except httpx.HTTPError:
            transport_failure = "request failed"
        else:
            logger.debug("response %s %s status %s", method, path, response.status_code)
            retry_after = _parse_retry_after(response.headers.get("Retry-After"))
            if response.status_code == 429 and attempt < MAX_ATTEMPTS:
                retry_after_limit: float | None = None
                retry_exceeded = False
                try:
                    waited = _pause(attempt, retry_after, waited)
                except _RetryLimitError as exc:
                    retry_exceeded = True
                    retry_after_limit = exc.retry_after
                if retry_exceeded:
                    raise RateLimitError(
                        "retry wait exceeds limit",
                        status_code=429,
                        retry_after=retry_after_limit,
                    )
                continue
            if response.status_code == 503 and retry_unavailable and attempt < MAX_ATTEMPTS:
                retry_after_limit = None
                retry_exceeded = False
                try:
                    waited = _pause(attempt, retry_after, waited)
                except _RetryLimitError as exc:
                    retry_exceeded = True
                    retry_after_limit = exc.retry_after
                if retry_exceeded:
                    raise RateLimitError(
                        "retry wait exceeds limit",
                        status_code=503,
                        retry_after=retry_after_limit,
                    )
                continue
            if response.status_code == 429:
                raise RateLimitError(
                    "rate limited",
                    status_code=429,
                    retry_after=retry_after,
                )
            if response.status_code >= 300:
                raise APIError(
                    f"request failed with status {response.status_code}",
                    status_code=response.status_code,
                )
            return response
        if should_retry:
            retry_exceeded = False
            try:
                waited = _pause(attempt, None, waited)
            except _RetryLimitError:
                retry_exceeded = True
            if retry_exceeded:
                raise TransportError("retry wait exceeds limit")
            continue
        raise TransportError(transport_failure)
    raise TransportError("request failed")
