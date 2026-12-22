"""Synchronous client. One request at a time."""

from __future__ import annotations

import json
import threading
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Self

import httpx
from pydantic import ValidationError

from mywhoosh_api_client._errors import (
    APIError,
    AuthenticationError,
    DeviceTrustError,
    ResponseError,
    SessionBusyError,
    TransportError,
)
from mywhoosh_api_client._models import LoginResult, _LoginResponse
from mywhoosh_api_client._session import MemorySessionStore, Session, SessionStore
from mywhoosh_api_client._transport import (
    DEFAULT_TIMEOUT,
    send,
    validate_user_agent_prefix,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from types import TracebackType

DEFAULT_BASE_URL = "https://services.mywhoosh.com"
LOGIN_PATH = "/http-service/api/login"
LOGIN_ACTION = 1001
DEFAULT_PLATFORM = "Android"
DEFAULT_DEVICE_NAME = "mywhoosh-api-client"
_SESSION_BUSY = "already logged in"
_DEVICE_TRUST = "device trust"
_DEVICE_TRUST_LOGIN_TYPE = 6
_DEVICE_TRUST_MESSAGE = (
    "device approval required; confirm the device from the email and log in again "
    "with this client; later runs need a persistent SessionStore"
)


@dataclass(frozen=True, slots=True)
class Response:
    """A completed HTTP response. Headers and the raw client are not exposed."""

    status_code: int
    content: bytes


class Client:
    """Log in to one MyWhoosh account and send requests for that session.

    Paths must be relative. An absolute URL is rejected so the token cannot be
    sent to another host. Redirects are not followed, even when an injected
    ``http_client`` would follow them. ``platform`` defaults to ``Android``. ``device_name``
    defaults to ``mywhoosh-api-client``. ``user_agent_prefix`` is an optional
    ``name/version`` prefix, with an optional contact comment, prepended to the
    library User-Agent. A User-Agent on an injected ``http_client`` is replaced.
    ``base_url`` defaults to the public API.
    """

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        http_client: httpx.Client | None = None,
        timeout: httpx.Timeout | float | None = None,
        session_store: SessionStore | None = None,
        platform: str = DEFAULT_PLATFORM,
        device_name: str = DEFAULT_DEVICE_NAME,
        user_agent_prefix: str | None = None,
        reauth_on_401: bool = False,
    ) -> None:
        _require_label("platform", platform)
        _require_label("device_name", device_name)
        if user_agent_prefix is not None:
            validate_user_agent_prefix(user_agent_prefix)
        self._base_url = base_url
        self._timeout = DEFAULT_TIMEOUT if timeout is None else timeout
        self._lock = threading.RLock()
        self._closed = False
        self._owns_http_client = http_client is None
        self._http = http_client if http_client is not None else httpx.Client(base_url=base_url)
        self._session_store = session_store if session_store is not None else MemorySessionStore()
        self._platform = platform
        self._device_name = device_name
        self._user_agent_prefix = user_agent_prefix
        self._reauth_on_401 = reauth_on_401
        self._username: str | None = None
        self._password: str | None = None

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
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._password = None
            self._username = None
            if self._owns_http_client:
                self._http.close()

    def login(self, username: str, password: str) -> LoginResult:
        """Log in and store the access token. The password is not written to logs."""
        with self._lock:
            if self._closed:
                raise TransportError("client is closed")
            result = self._login(username, password)
            if self._reauth_on_401:
                self._username = username
                self._password = password
            else:
                self._username = None
                self._password = None
            return result

    def logout(self) -> None:
        """Clear the stored token. The device id stays. A server logout path is not called yet."""
        with self._lock:
            if self._closed:
                raise TransportError("client is closed")
            session = self._session_store.load()
            if session is not None and session.access_token is not None:
                self._session_store.save(Session(device_id=session.device_id))
            self._username = None
            self._password = None

    def _login(self, username: str, password: str) -> LoginResult:
        device_id = self._device_id_for_login()
        body: dict[str, object] = {
            "Username": username,
            "Password": password,
            "Action": LOGIN_ACTION,
            "CorrelationId": str(uuid.uuid4()),
            "DeviceId": device_id,
            "Authorization": "",
            "Platform": self._platform,
            "DeviceName": self._device_name,
        }
        try:
            response = self._request("POST", LOGIN_PATH, json=body, authorize=False)
        except APIError as exc:
            if exc.status_code == 401:
                raise AuthenticationError("login failed") from exc
            raise
        payload = _json_object(response.content)
        message = payload.get("Message")
        if payload.get("Success") is False:
            if isinstance(message, str) and _SESSION_BUSY in message.lower():
                raise SessionBusyError("account already has an open session")
            if _device_trust_required(payload):
                raise DeviceTrustError(_DEVICE_TRUST_MESSAGE)
            raise AuthenticationError("login failed")
        if not _has_access_token(payload) and _device_trust_required(payload):
            raise DeviceTrustError(_DEVICE_TRUST_MESSAGE)
        try:
            parsed = _LoginResponse.model_validate(payload)
        except ValidationError as exc:
            raise ResponseError(_incomplete_login_message(exc)) from None
        self._session_store.save(Session(device_id=device_id, access_token=parsed.access_token))
        return LoginResult(whoosh_id=parsed.whoosh_id)

    def _device_id_for_login(self) -> str:
        session = self._session_store.load()
        if session is not None:
            return session.device_id
        device_id = str(uuid.uuid4())
        self._session_store.save(Session(device_id=device_id))
        return device_id

    def _access_token(self) -> str | None:
        session = self._session_store.load()
        if session is None:
            return None
        return session.access_token

    def _request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        content: bytes | str | None = None,
        json: object | None = None,
        authorize: bool = True,
    ) -> Response:
        """Send one request and return its status and body."""
        with self._lock:
            if self._closed:
                raise TransportError("client is closed")
            request_headers = dict(headers or {})
            if authorize:
                token = self._access_token()
                if token is not None and "Authorization" not in request_headers:
                    request_headers["Authorization"] = f"Bearer {token}"
            try:
                return self._send(method, url, request_headers, content, json)
            except APIError as exc:
                if exc.status_code != 401 or not authorize:
                    raise
                if (
                    self._reauth_on_401
                    and self._username is not None
                    and self._password is not None
                ):
                    self._login(self._username, self._password)
                    retry_headers = dict(headers or {})
                    token = self._access_token()
                    if token is not None and "Authorization" not in retry_headers:
                        retry_headers["Authorization"] = f"Bearer {token}"
                    try:
                        return self._send(method, url, retry_headers, content, json)
                    except APIError as retry_exc:
                        if retry_exc.status_code == 401:
                            raise AuthenticationError("token was rejected") from retry_exc
                        raise
                raise AuthenticationError("token was rejected") from exc

    def _send(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        content: bytes | str | None,
        json_body: object | None,
    ) -> Response:
        with self._lock:
            response = send(
                self._http,
                method=method,
                base_url=self._base_url,
                url=url,
                headers=headers,
                content=content,
                json=json_body,
                timeout=self._timeout,
                user_agent_prefix=self._user_agent_prefix,
            )
        return Response(status_code=response.status_code, content=response.content)


def _require_label(name: str, value: str) -> None:
    if value == "" or value.strip() != value:
        raise ValueError(f"{name} must be a non-empty string without surrounding spaces")


def _device_trust_required(payload: dict[str, object]) -> bool:
    if payload.get("LoginType") == _DEVICE_TRUST_LOGIN_TYPE:
        return True
    message = payload.get("Message")
    return isinstance(message, str) and _DEVICE_TRUST in message.lower()


def _has_access_token(payload: dict[str, object]) -> bool:
    token = payload.get("AccessToken")
    return isinstance(token, str) and token != ""


def _json_object(content: bytes) -> dict[str, object]:
    try:
        payload = json.loads(content)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ResponseError("login response is not JSON") from exc
    if not isinstance(payload, dict):
        raise ResponseError("login response is not an object")
    return payload


def _incomplete_login_message(exc: ValidationError) -> str:
    details: list[str] = []
    for error in exc.errors():
        loc = ".".join(str(part) for part in error.get("loc", ()))
        kind = str(error.get("type", "invalid"))
        details.append(f"{loc}:{kind}" if loc else kind)
    if not details:
        return "login response is incomplete"
    return "login response is incomplete: " + ", ".join(details)
