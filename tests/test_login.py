import json
import logging
import traceback
from collections.abc import Callable

import httpx
import pytest

from mywhoosh_api_client import (
    APIError,
    AuthenticationError,
    Client,
    LoginResult,
    ResponseError,
    SessionBusyError,
    TransportError,
)
from mywhoosh_api_client._client import LOGIN_PATH

BASE_URL = "https://example.test"
USERNAME = "rider@example.test"
CALLER_VALUE = "secret-password"
ACCESS = "secret-token"


def _login_client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    platform: str | None = None,
    reauth_on_401: bool = False,
) -> tuple[Client, httpx.Client]:
    http_client = httpx.Client(transport=httpx.MockTransport(handler), base_url=BASE_URL)
    client = Client(
        base_url=BASE_URL,
        http_client=http_client,
        platform=platform,
        reauth_on_401=reauth_on_401,
    )
    return client, http_client


def _success_body() -> dict[str, object]:
    return {
        "Success": True,
        "AccessToken": ACCESS,
        "RefreshToken": "secret-refresh",
        "WhooshId": "00000000-0000-0000-0000-000000000001",
        "Username": USERNAME,
    }


def test_login_stores_token_and_omits_platform_by_default() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["authorization"] = request.headers.get("Authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_success_body())

    client, http_client = _login_client(handler)
    result = client.login(USERNAME, CALLER_VALUE)
    assert isinstance(result, LoginResult)
    assert result.whoosh_id == "00000000-0000-0000-0000-000000000001"
    assert not hasattr(result, "access_token")
    assert not hasattr(result, "refresh_token")
    dumped = result.model_dump()
    assert ACCESS not in str(dumped)
    assert "secret-refresh" not in str(dumped)
    assert seen["path"] == LOGIN_PATH
    assert seen["authorization"] is None
    body = seen["body"]
    assert isinstance(body, dict)
    assert body["Username"] == USERNAME
    assert body["Password"] == CALLER_VALUE
    assert body["Action"] == 1001
    assert "Platform" not in body
    assert ACCESS not in repr(result)
    assert "secret-refresh" not in repr(result)
    assert CALLER_VALUE not in repr(client)
    assert ACCESS not in repr(client)
    client.close()
    http_client.close()


def test_login_sends_platform_when_set() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_success_body())

    client, http_client = _login_client(handler, platform="Desktop")
    client.login(USERNAME, CALLER_VALUE)
    body = seen["body"]
    assert isinstance(body, dict)
    assert body["Platform"] == "Desktop"
    client.close()
    http_client.close()


def test_login_rejects_blank_platform() -> None:
    with pytest.raises(ValueError, match="platform"):
        Client(base_url=BASE_URL, platform="")


def test_logout_clears_the_token() -> None:
    seen: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            return httpx.Response(200, json=_success_body())
        seen.append(request.headers.get("Authorization"))
        return httpx.Response(200, json={"ok": True})

    client, http_client = _login_client(handler)
    client.login(USERNAME, CALLER_VALUE)
    client._request("GET", "/later")
    client.logout()
    client._request("GET", "/later")
    assert seen == [f"Bearer {ACCESS}", None]
    client.close()
    http_client.close()


def test_session_busy_response_raises_session_busy_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "Success": False,
                "Message": "You are already logged in from another device",
            },
        )

    client, http_client = _login_client(handler)
    with pytest.raises(SessionBusyError, match="open session"):
        client.login(USERNAME, CALLER_VALUE)
    client.close()
    http_client.close()


def test_failed_login_raises_authentication_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"Success": False, "Message": "Authentication failed"})

    client, http_client = _login_client(handler)
    with pytest.raises(AuthenticationError, match="login failed"):
        client.login(USERNAME, CALLER_VALUE)
    client.close()
    http_client.close()


def test_login_401_does_not_retry_login() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(401)

    client, http_client = _login_client(handler)
    with pytest.raises(AuthenticationError, match="login failed"):
        client.login(USERNAME, CALLER_VALUE)
    assert calls["count"] == 1
    client.close()
    http_client.close()


def test_401_without_reauth_does_not_log_in_again() -> None:
    calls = {"login": 0, "later": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_success_body())
        calls["later"] += 1
        return httpx.Response(401)

    client, http_client = _login_client(handler)
    client.login(USERNAME, CALLER_VALUE)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client._request("GET", "/later")
    assert calls == {"login": 1, "later": 1}
    client.close()
    http_client.close()


def test_401_with_reauth_logs_in_once_more() -> None:
    calls = {"login": 0, "later": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_success_body())
        calls["later"] += 1
        if calls["later"] == 1:
            return httpx.Response(401)
        return httpx.Response(200, json={"ok": True})

    client, http_client = _login_client(handler, reauth_on_401=True)
    client.login(USERNAME, CALLER_VALUE)
    response = client._request("GET", "/later")
    assert response.status_code == 200
    assert calls == {"login": 2, "later": 2}
    client.close()
    http_client.close()


def test_incomplete_login_response_raises_response_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"Success": True})

    client, http_client = _login_client(handler)
    with pytest.raises(ResponseError, match="incomplete") as caught:
        client.login(USERNAME, CALLER_VALUE)
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__ is True
    client.close()
    http_client.close()


def test_non_json_login_response_raises_response_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not-json-secret-token")

    client, http_client = _login_client(handler)
    with pytest.raises(ResponseError, match="not JSON") as caught:
        client.login(USERNAME, CALLER_VALUE)
    assert "not-json-secret-token" not in str(caught.value)
    assert caught.value.__cause__ is not None
    client.close()
    http_client.close()


def test_login_and_logout_fail_when_closed() -> None:
    client, http_client = _login_client(lambda _request: httpx.Response(200, json=_success_body()))
    client.close()
    with pytest.raises(TransportError, match="closed"):
        client.login(USERNAME, CALLER_VALUE)
    with pytest.raises(TransportError, match="closed"):
        client.logout()
    http_client.close()


def test_login_http_error_is_not_mapped_to_authentication() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(400)

    client, http_client = _login_client(handler)
    with pytest.raises(APIError, match="400"):
        client.login(USERNAME, CALLER_VALUE)
    client.close()
    http_client.close()


def test_reauth_retry_keeps_a_non_401_api_error() -> None:
    calls = {"later": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            return httpx.Response(200, json=_success_body())
        calls["later"] += 1
        if calls["later"] == 1:
            return httpx.Response(401)
        return httpx.Response(500)

    client, http_client = _login_client(handler, reauth_on_401=True)
    client.login(USERNAME, CALLER_VALUE)
    with pytest.raises(APIError, match="500"):
        client._request("GET", "/later")
    client.close()
    http_client.close()


def test_reauth_still_fails_when_retry_is_unauthorized() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            return httpx.Response(200, json=_success_body())
        return httpx.Response(401)

    client, http_client = _login_client(handler, reauth_on_401=True)
    client.login(USERNAME, CALLER_VALUE)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client._request("GET", "/later")
    client.close()
    http_client.close()


def test_login_json_array_raises_response_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=["nope"])

    client, http_client = _login_client(handler)
    with pytest.raises(ResponseError, match="not an object") as caught:
        client.login(USERNAME, CALLER_VALUE)
    assert "nope" not in str(caught.value)
    client.close()
    http_client.close()


def test_response_error_traceback_omits_response_values() -> None:
    token_as_number = 12345678
    whoosh_id = "secret-whoosh-id"

    def wrong_token_type(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"Success": True, "AccessToken": token_as_number, "WhooshId": whoosh_id},
        )

    def missing_token(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"Success": True, "WhooshId": whoosh_id})

    for handler in (wrong_token_type, missing_token):
        client, http_client = _login_client(handler)
        with pytest.raises(ResponseError, match="incomplete") as caught:
            client.login(USERNAME, CALLER_VALUE)
        text = "".join(
            traceback.format_exception(caught.type, caught.value, caught.tb),
        )
        assert str(token_as_number) not in text
        assert whoosh_id not in text
        assert ACCESS not in text
        client.close()
        http_client.close()


def test_non_utf8_login_response_raises_response_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"\x80abc")

    client, http_client = _login_client(handler)
    with pytest.raises(ResponseError, match="not JSON") as caught:
        client.login(USERNAME, CALLER_VALUE)
    assert caught.value.__cause__ is not None
    client.close()
    http_client.close()


def test_login_logs_omit_password_and_token(caplog: pytest.LogCaptureFixture) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_success_body())

    client, http_client = _login_client(handler)
    with caplog.at_level(logging.DEBUG, logger="mywhoosh_api_client"):
        client.login(USERNAME, CALLER_VALUE)
    assert CALLER_VALUE not in caplog.text
    assert ACCESS not in caplog.text
    assert USERNAME not in caplog.text
    client.close()
    http_client.close()
