"""Synchronous client. One request at a time. MyWhoosh paths are added later."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, Self

import httpx

from mywhoosh_api_client._errors import TransportError
from mywhoosh_api_client._transport import DEFAULT_TIMEOUT, send

if TYPE_CHECKING:
    from collections.abc import Mapping
    from types import TracebackType

__all__ = ["Client", "Response"]


@dataclass(frozen=True, slots=True)
class Response:
    """A completed HTTP response. Headers and the raw client are not exposed."""

    status_code: int
    content: bytes


class Client:
    """Send HTTP requests for one caller.

    Paths must be relative. An absolute URL is rejected so a later token cannot
    be sent to another host.
    """

    def __init__(
        self,
        base_url: str,
        *,
        http_client: httpx.Client | None = None,
        timeout: httpx.Timeout | float | None = None,
    ) -> None:
        self._base_url = base_url
        self._timeout = DEFAULT_TIMEOUT if timeout is None else timeout
        self._lock = threading.Lock()
        self._closed = False
        self._owns_http_client = http_client is None
        self._http = http_client if http_client is not None else httpx.Client(base_url=base_url)

    def __repr__(self) -> str:
        return f"Client({self._base_url!r})"

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """Close the HTTP client this object created. An injected client stays open."""
        if self._closed:
            return
        self._closed = True
        if self._owns_http_client:
            self._http.close()

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        content: bytes | str | None = None,
        json: object | None = None,
    ) -> Response:
        """Send one request and return its status and body."""
        if self._closed:
            raise TransportError("client is closed")
        with self._lock:
            response = send(
                self._http,
                method=method,
                base_url=self._base_url,
                url=url,
                headers=dict(headers or {}),
                content=content,
                json=json,
                timeout=self._timeout,
            )
        return Response(status_code=response.status_code, content=response.content)
