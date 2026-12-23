"""Download one file from a host that must not receive the account token."""

from __future__ import annotations

import copy
import ipaddress
import logging
import re
from typing import TYPE_CHECKING

import httpx

from mywhoosh_api_client._errors import APIError, RateLimitError, ResponseError, TransportError
from mywhoosh_api_client._fit import check_fit
from mywhoosh_api_client._transport import (
    MAX_ATTEMPTS,
    MAX_RETRY_WAIT_SECONDS,
    _backoff,
    _parse_retry_after,
    _sleep,
    _user_agent,
)

if TYPE_CHECKING:
    from http.cookiejar import Cookie, CookieJar

logger = logging.getLogger("mywhoosh_api_client")

MAX_FILE_BYTES = 32 * 1024 * 1024
_FILE_URL_ERROR = "file URL is not allowed"
_NUMBER_LABEL = re.compile(r"^(?:[0-9]+|0x[0-9a-f]*)$")


def download_file(
    http: httpx.Client,
    url: str,
    *,
    timeout: httpx.Timeout | float,
    user_agent_prefix: str | None = None,
) -> bytes:
    """GET one file and return its bytes. The URL is not logged."""
    target = _allowed_file_url(url)
    timeout_value = timeout if isinstance(timeout, httpx.Timeout) else httpx.Timeout(timeout)
    headers = {
        "Accept-Encoding": "identity",
        "User-Agent": _user_agent(user_agent_prefix),
    }
    waited = 0.0
    for attempt in range(1, MAX_ATTEMPTS + 1):
        logger.debug("file request attempt %s", attempt)
        payload: bytes | None = None
        failure = "request failed"
        retry_after: float | None = None
        retryable = False
        status_code: int | None = None
        try:
            payload, status_code, retry_after = _read_once(
                http,
                target,
                headers=headers,
                timeout=timeout_value,
            )
        except httpx.TimeoutException as exc:
            logger.debug("file request failed: %s", type(exc).__name__)
            failure = "request timed out"
            retryable = True
        except httpx.TransportError as exc:
            logger.debug("file request failed: %s", type(exc).__name__)
            failure = "connection failed"
            retryable = True
        except httpx.HTTPError as exc:
            logger.debug("file request failed: %s", type(exc).__name__)
        else:
            if payload is not None:
                return payload
            retryable = status_code == 429 or status_code == 503
            if not (retryable and attempt < MAX_ATTEMPTS):
                if status_code == 429:
                    raise RateLimitError(
                        "rate limited",
                        status_code=429,
                        retry_after=retry_after,
                    )
                raise APIError(
                    f"request failed with status {status_code}",
                    status_code=status_code,
                )
        if retryable and attempt < MAX_ATTEMPTS:
            delay = retry_after if retry_after is not None else _backoff(attempt)
            if waited + delay > MAX_RETRY_WAIT_SECONDS:
                if status_code is None:
                    raise TransportError("retry wait exceeds limit")
                raise RateLimitError(
                    "retry wait exceeds limit",
                    status_code=status_code,
                    retry_after=delay,
                )
            if delay > 0:
                _sleep(delay)
            waited += delay
            continue
        raise TransportError(failure)
    raise TransportError("request failed")


def download_fit_file(
    http: httpx.Client,
    url: str,
    *,
    timeout: httpx.Timeout | float,
    user_agent_prefix: str | None = None,
) -> bytes:
    """GET one FIT file and return its bytes. The URL is not logged."""
    payload = download_file(
        http,
        url,
        timeout=timeout,
        user_agent_prefix=user_agent_prefix,
    )
    check_fit(payload)
    return payload


def _allowed_file_url(url: str) -> httpx.URL:
    parsed: httpx.URL | None = None
    host = ""
    invalid = False
    try:
        parsed = httpx.URL(url)
        host = parsed.host
    except (httpx.InvalidURL, ValueError):
        invalid = True
    if invalid or parsed is None:
        raise ResponseError(_FILE_URL_ERROR)
    if (
        parsed.scheme != "https"
        or host == ""
        or parsed.username
        or parsed.password
        or parsed.port not in (None, 443)
        or _blocked_host(host)
    ):
        raise ResponseError(_FILE_URL_ERROR)
    return parsed


def _blocked_host(host: str) -> bool:
    if ":" in host:
        return True
    lowered = host.lower().rstrip(".")
    if lowered == "localhost" or lowered.endswith(".localhost"):
        return True
    last = lowered.rsplit(".", 1)[-1]
    if _NUMBER_LABEL.fullmatch(last) is not None:
        return True
    try:
        ipaddress.ip_address(lowered)
    except ValueError:
        return False
    return True


def _read_once(
    http: httpx.Client,
    url: httpx.URL,
    *,
    headers: dict[str, str],
    timeout: httpx.Timeout,
) -> tuple[bytes | None, int, float | None]:
    request = httpx.Request(
        "GET",
        url,
        headers=headers,
        extensions={"timeout": timeout.as_dict()},
    )
    saved_cookies = _snapshot_host_cookies(http.cookies.jar, url.host)
    response: httpx.Response | None = None
    try:
        response = http.send(
            request,
            auth=None,
            follow_redirects=False,
            stream=True,
        )
        logger.debug("file response status %s", response.status_code)
        retry_after = _parse_retry_after(response.headers.get("Retry-After"))
        if response.status_code != 200:
            return None, response.status_code, retry_after
        declared = None
        if _identity_encoding(response.headers.get("Content-Encoding")):
            declared = _content_length(response.headers.get("Content-Length"))
            if declared is not None and declared > MAX_FILE_BYTES:
                raise ResponseError("file is too large")
        payload = _read_body(response)
        if declared is not None and len(payload) != declared:
            raise httpx.RemoteProtocolError("incomplete file")
        return payload, response.status_code, retry_after
    finally:
        if response is not None:
            response.close()
        _restore_host_cookies(http.cookies.jar, url.host, saved_cookies)


def _identity_encoding(value: str | None) -> bool:
    if value is None:
        return True
    return value.strip().lower() in {"", "identity"}


def _cookie_domain_matches(domain: str | None, host: str) -> bool:
    if domain is None or domain == "":
        return False
    cookie_domain = domain.lower().lstrip(".")
    host_name = host.lower().rstrip(".")
    return host_name == cookie_domain or host_name.endswith("." + cookie_domain)


def _snapshot_host_cookies(jar: CookieJar, host: str) -> list[Cookie]:
    return [copy.copy(cookie) for cookie in jar if _cookie_domain_matches(cookie.domain, host)]


def _restore_host_cookies(jar: CookieJar, host: str, saved: list[Cookie]) -> None:
    saved_keys = {(cookie.domain, cookie.path, cookie.name) for cookie in saved}
    for cookie in list(jar):
        if not _cookie_domain_matches(cookie.domain, host):
            continue
        key = (cookie.domain, cookie.path, cookie.name)
        if key not in saved_keys:
            jar.clear(cookie.domain, cookie.path, cookie.name)
    for cookie in saved:
        jar.set_cookie(copy.copy(cookie))


def _content_length(value: str | None) -> int | None:
    if value is None:
        return None
    stripped = value.strip()
    if stripped.isascii() and stripped.isdigit():
        return int(stripped)
    return None


def _read_body(response: httpx.Response) -> bytes:
    chunks: list[bytes] = []
    total = 0
    for chunk in response.iter_bytes():
        total += len(chunk)
        if total > MAX_FILE_BYTES:
            raise ResponseError("file is too large")
        chunks.append(chunk)
    return b"".join(chunks)
