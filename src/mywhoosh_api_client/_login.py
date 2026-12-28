"""Parse login and token refresh responses. Tokens stay out of errors."""

from __future__ import annotations

from pydantic import ValidationError

from mywhoosh_api_client._errors import (
    AuthenticationError,
    DeviceTrustError,
    ResponseError,
    SessionBusyError,
)
from mywhoosh_api_client._models import _LoginResponse, _RefreshResponse
from mywhoosh_api_client._payload import incomplete_message, json_object

LOGIN_PATH = "/http-service/api/login"
LOGIN_ACTION = 1001
REFRESH_PATH = "/http-service/api/tokens/generate"
_SESSION_BUSY = "already logged in"
_SESSION_BUSY_LOGIN_TYPE = 4
_DEVICE_TRUST = "device trust"
_DEVICE_TRUST_LOGIN_TYPE = 6
DEVICE_TRUST_MESSAGE = (
    "device approval required; confirm the device from the email and log in again "
    "with this client; later runs need a persistent SessionStore"
)


def parse_login(content: bytes) -> _LoginResponse:
    """Return the tokens and optional Whoosh id from a login body."""
    payload = json_object(content, "login")
    if payload.get("Success") is False:
        if _session_busy(payload):
            raise SessionBusyError("account already has an open session")
        if _device_trust_required(payload):
            raise DeviceTrustError(DEVICE_TRUST_MESSAGE)
        raise AuthenticationError("login failed")
    if not _has_access_token(payload) and _device_trust_required(payload):
        raise DeviceTrustError(DEVICE_TRUST_MESSAGE)
    incomplete = "login response is incomplete"
    try:
        return _LoginResponse.model_validate(payload)
    except ValidationError as exc:
        incomplete = incomplete_message("login", exc)
    raise ResponseError(incomplete)


def parse_refresh(content: bytes) -> _RefreshResponse:
    """Return the new tokens from a token refresh body."""
    payload = json_object(content, "token refresh")
    if payload.get("Success") is False:
        raise AuthenticationError("token refresh failed")
    incomplete = "token refresh response is incomplete"
    try:
        return _RefreshResponse.model_validate(payload)
    except ValidationError as exc:
        incomplete = incomplete_message("token refresh", exc)
    raise ResponseError(incomplete)


def _session_busy(payload: dict[str, object]) -> bool:
    login_type = payload.get("LoginType")
    if (
        isinstance(login_type, int)
        and not isinstance(login_type, bool)
        and login_type == _SESSION_BUSY_LOGIN_TYPE
    ):
        return True
    message = payload.get("Message")
    return isinstance(message, str) and _SESSION_BUSY in message.lower()


def _device_trust_required(payload: dict[str, object]) -> bool:
    if payload.get("LoginType") == _DEVICE_TRUST_LOGIN_TYPE:
        return True
    message = payload.get("Message")
    return isinstance(message, str) and _DEVICE_TRUST in message.lower()


def _has_access_token(payload: dict[str, object]) -> bool:
    token = payload.get("AccessToken")
    return isinstance(token, str) and token != ""
