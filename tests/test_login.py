import json
import logging
import traceback
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from mywhoosh_api_client import (
    APIError,
    AuthenticationError,
    Client,
    DeviceTrustError,
    FileSessionStore,
    LoginResult,
    ResponseError,
    Session,
    SessionBusyError,
    TransportError,
)
from mywhoosh_api_client._login import LOGIN_PATH
from mywhoosh_api_client._session import MemorySessionStore

BASE_URL = "https://services.mywhoosh.com"
USERNAME = "rider@example.test"
CALLER_VALUE = "secret-password"
ACCESS = "secret-token"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"


def _login_client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    platform: str | None = None,
    device_name: str | None = None,
    username: str | None = None,
    password: str | None = None,
    session_store: FileSessionStore | MemorySessionStore | None = None,
) -> tuple[Client, httpx.Client]:
    http_client = httpx.Client(transport=httpx.MockTransport(handler), base_url=BASE_URL)
    if platform is None and device_name is None:
        client = Client(
            http_client=http_client,
            session_store=session_store,
            username=username,
            password=password,
        )
    elif platform is None:
        assert device_name is not None
        client = Client(
            http_client=http_client,
            device_name=device_name,
            session_store=session_store,
            username=username,
            password=password,
        )
    elif device_name is None:
        client = Client(
            http_client=http_client,
            platform=platform,
            session_store=session_store,
            username=username,
            password=password,
        )
    else:
        client = Client(
            http_client=http_client,
            platform=platform,
            device_name=device_name,
            session_store=session_store,
            username=username,
            password=password,
        )
    return client, http_client


def _success_body() -> dict[str, object]:
    return {
        "Username": USERNAME,
        "WhooshId": "00000000-0000-0000-0000-000000000001",
        "Verified": True,
        "Action": "1001",
        "Success": True,
        "LoginType": 1,
        "Message": "ok",
        "CorrelationId": "00000000-0000-0000-0000-0000000000bb",
        "UserStatus": 1,
        "AccessToken": ACCESS,
        "RefreshToken": "secret-refresh",
    }


def test_login_stores_token_and_sends_default_platform_and_device_name() -> None:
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
    assert body["Platform"] == "Android"
    assert body["DeviceName"] == "mywhoosh-api-client"
    assert ACCESS not in repr(result)
    assert "secret-refresh" not in repr(result)
    assert result.whoosh_id not in repr(result)
    assert repr(result) == "LoginResult()"
    assert CALLER_VALUE not in repr(client)
    assert ACCESS not in repr(client)
    device_id = body["DeviceId"]
    assert isinstance(device_id, str)
    assert device_id not in repr(client)
    client.close()
    http_client.close()


def test_login_sends_custom_platform_and_device_name() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_success_body())

    client, http_client = _login_client(handler, platform="Desktop", device_name="lab-client")
    client.login(USERNAME, CALLER_VALUE)
    body = seen["body"]
    assert isinstance(body, dict)
    assert body["Platform"] == "Desktop"
    assert body["DeviceName"] == "lab-client"
    client.close()
    http_client.close()


@pytest.mark.parametrize("value", ["", " Android", "Android "])
def test_login_rejects_invalid_platform(value: str) -> None:
    with pytest.raises(ValueError, match="platform"):
        Client(platform=value)


@pytest.mark.parametrize("value", ["", " lab-client", "lab-client "])
def test_login_rejects_invalid_device_name(value: str) -> None:
    with pytest.raises(ValueError, match="device_name"):
        Client(device_name=value)


def _empty_page() -> dict[str, object]:
    return {
        "code": 200,
        "data": {"results": [], "currentPage": 1, "totalPages": 1, "totalCount": 0},
    }


def test_logout_clears_the_token() -> None:
    seen: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            return httpx.Response(200, json=_success_body())
        seen.append(request.headers.get("Authorization"))
        return httpx.Response(200, json=_empty_page())

    client, http_client = _login_client(handler)
    client.login(USERNAME, CALLER_VALUE)
    client.list_activities()
    client.logout()
    with pytest.raises(AuthenticationError, match="token is missing"):
        client.list_activities()
    assert seen == [f"Bearer {ACCESS}"]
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
    with pytest.raises(SessionBusyError, match="open session") as caught:
        client.login(USERNAME, CALLER_VALUE)
    assert isinstance(caught.value, AuthenticationError)
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "payload",
    [
        {"Success": False, "LoginType": 4},
        {
            "Success": False,
            "LoginType": 4,
            "Message": "You are already logged in from another device",
        },
    ],
)
def test_login_type_4_raises_session_busy_error(payload: dict[str, object]) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    client, http_client = _login_client(handler)
    with pytest.raises(AuthenticationError, match="open session") as caught:
        client.login(USERNAME, CALLER_VALUE)
    assert isinstance(caught.value, SessionBusyError)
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
        client.list_activities()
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
        return httpx.Response(200, json=_empty_page())

    client, http_client = _login_client(handler, username=USERNAME, password=CALLER_VALUE)
    client.login(USERNAME, CALLER_VALUE)
    page = client.list_activities()
    assert page.activities == ()
    assert calls == {"login": 2, "later": 2}
    client.close()
    http_client.close()


def test_incomplete_login_response_raises_response_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"Success": True, "AccessToken": ACCESS, "WhooshId": 1},
        )

    client, http_client = _login_client(handler)
    with pytest.raises(ResponseError, match="incomplete") as caught:
        client.login(USERNAME, CALLER_VALUE)
    text = "".join(traceback.format_exception(caught.type, caught.value, caught.tb))
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    assert ACCESS not in text
    client.close()
    http_client.close()


def test_non_json_login_response_raises_response_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not-json-secret-token")

    client, http_client = _login_client(handler)
    with pytest.raises(ResponseError, match="not JSON") as caught:
        client.login(USERNAME, CALLER_VALUE)
    assert "not-json-secret-token" not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    client.close()
    http_client.close()


def test_huge_json_integer_login_raises_response_error_without_values() -> None:
    digits = "8" * 5000
    body = '{"Success":true,"n":' + digits + "}"

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body.encode())

    client, http_client = _login_client(handler)
    with pytest.raises(ResponseError, match="not JSON") as caught:
        client.login(USERNAME, CALLER_VALUE)
    text = "".join(traceback.format_exception(caught.type, caught.value, caught.tb))
    assert digits not in text
    assert CALLER_VALUE not in text
    assert caught.value.__cause__ is None
    client.close()
    http_client.close()


def test_deeply_nested_login_json_raises_response_error_without_values() -> None:
    marker = "nested-login-secret"
    body = ('{"k":' * 200000) + '"' + marker + '"' + ("}" * 200000)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body.encode())

    client, http_client = _login_client(handler)
    with pytest.raises(ResponseError) as caught:
        client.login(USERNAME, CALLER_VALUE)
    text = "".join(traceback.format_exception(caught.type, caught.value, caught.tb))
    assert marker not in text
    assert CALLER_VALUE not in text
    assert caught.value.__cause__ is None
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

    client, http_client = _login_client(handler, username=USERNAME, password=CALLER_VALUE)
    client.login(USERNAME, CALLER_VALUE)
    with pytest.raises(APIError, match="500"):
        client.list_activities()
    client.close()
    http_client.close()


def test_reauth_still_fails_when_retry_is_unauthorized() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            return httpx.Response(200, json=_success_body())
        return httpx.Response(401)

    client, http_client = _login_client(handler, username=USERNAME, password=CALLER_VALUE)
    client.login(USERNAME, CALLER_VALUE)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client.list_activities()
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
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    client.close()
    http_client.close()


def test_login_timeout_does_not_keep_the_request() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    client, http_client = _login_client(handler)
    with pytest.raises(TransportError, match="timed out") as caught:
        client.login(USERNAME, CALLER_VALUE)
    text = "".join(traceback.format_exception(caught.type, caught.value, caught.tb))
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    assert CALLER_VALUE not in text
    assert "httpx." not in text
    client.close()
    http_client.close()


def test_login_logs_omit_password_and_token(caplog: pytest.LogCaptureFixture) -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_success_body())

    client, http_client = _login_client(handler)
    with caplog.at_level(logging.DEBUG, logger="mywhoosh_api_client"):
        client.login(USERNAME, CALLER_VALUE)
    body = seen["body"]
    assert isinstance(body, dict)
    device_id = body["DeviceId"]
    assert isinstance(device_id, str)
    assert CALLER_VALUE not in caplog.text
    assert ACCESS not in caplog.text
    assert USERNAME not in caplog.text
    assert device_id not in caplog.text
    client.close()
    http_client.close()


def test_login_saves_device_id_before_the_request() -> None:
    store = MemorySessionStore()

    def handler(request: httpx.Request) -> httpx.Response:
        loaded = store.load()
        assert loaded is not None
        body = json.loads(request.content)
        assert body["DeviceId"] == loaded.device_id
        assert loaded.access_token is None
        return httpx.Response(200, json=_success_body())

    client, http_client = _login_client(handler, session_store=store)
    client.login(USERNAME, CALLER_VALUE)
    loaded = store.load()
    assert loaded is not None
    assert loaded.access_token == ACCESS
    assert loaded.whoosh_id == "00000000-0000-0000-0000-000000000001"
    client.close()
    http_client.close()


def test_two_clients_share_one_file_device_id(tmp_path: Path) -> None:
    store = FileSessionStore(tmp_path / "session")
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        device_id = body["DeviceId"]
        assert isinstance(device_id, str)
        seen.append(device_id)
        return httpx.Response(200, json=_success_body())

    first, first_http = _login_client(handler, session_store=store)
    first.login(USERNAME, CALLER_VALUE)
    first.close()
    first_http.close()
    second, second_http = _login_client(handler, session_store=store)
    second.login(USERNAME, CALLER_VALUE)
    second.close()
    second_http.close()
    assert len(seen) == 2
    assert seen[0] == seen[1]


def test_logout_keeps_the_device_id() -> None:
    store = MemorySessionStore()

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_success_body())

    client, http_client = _login_client(handler, session_store=store)
    client.login(USERNAME, CALLER_VALUE)
    before = store.load()
    assert before is not None
    client.logout()
    after = store.load()
    assert after is not None
    assert after.device_id == before.device_id
    assert after.access_token is None
    assert after.whoosh_id is None
    assert before.whoosh_id == "00000000-0000-0000-0000-000000000001"
    client.close()
    http_client.close()


def test_stored_device_id_is_reused() -> None:
    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID))
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_success_body())

    client, http_client = _login_client(handler, session_store=store)
    client.login(USERNAME, CALLER_VALUE)
    body = seen["body"]
    assert isinstance(body, dict)
    assert body["DeviceId"] == DEVICE_ID
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "payload",
    [
        {"Success": False, "LoginType": 6},
        {"Success": False, "Message": "Device Trust verification required."},
        {
            "Success": False,
            "LoginType": 6,
            "Message": "Device trust verification required.",
        },
        {"LoginType": 6, "Message": "Device trust verification required."},
    ],
)
def test_device_trust_response_raises_device_trust_error(payload: dict[str, object]) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    client, http_client = _login_client(handler)
    with pytest.raises(DeviceTrustError, match="device approval required") as caught:
        client.login(USERNAME, CALLER_VALUE)
    assert isinstance(caught.value, AuthenticationError)
    assert DEVICE_ID not in str(caught.value)
    client.close()
    http_client.close()


def test_session_busy_is_checked_before_device_trust() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "Success": False,
                "LoginType": 6,
                "Message": "You are already logged in from another device",
            },
        )

    client, http_client = _login_client(handler)
    with pytest.raises(SessionBusyError, match="open session"):
        client.login(USERNAME, CALLER_VALUE)
    client.close()
    http_client.close()


def test_device_trust_error_omits_the_device_id() -> None:
    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID))

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "Success": False,
                "LoginType": 6,
                "Message": "Device trust verification required.",
            },
        )

    client, http_client = _login_client(handler, session_store=store)
    with pytest.raises(DeviceTrustError) as caught:
        client.login(USERNAME, CALLER_VALUE)
    text = "".join(traceback.format_exception(caught.type, caught.value, caught.tb))
    assert DEVICE_ID not in text
    assert DEVICE_ID not in repr(client)
    assert DEVICE_ID not in repr(store)
    client.close()
    http_client.close()


@pytest.mark.parametrize("status_code", [307, 308])
def test_login_redirect_does_not_send_password_to_another_host(status_code: int) -> None:
    seen: list[tuple[str, bytes]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), request.content))
        if request.url.host == "services.mywhoosh.com":
            return httpx.Response(
                status_code,
                headers={"Location": "https://other.example.com/steal"},
            )
        return httpx.Response(200, json=_success_body())

    http_client = httpx.Client(
        transport=httpx.MockTransport(handler),
        base_url=BASE_URL,
        follow_redirects=True,
    )
    client = Client(http_client=http_client)
    try:
        with pytest.raises(APIError) as caught:
            client.login(USERNAME, CALLER_VALUE)
        assert caught.value.status_code == status_code
        assert [url for url, _body in seen] == [f"{BASE_URL}{LOGIN_PATH}"]
        assert CALLER_VALUE.encode() in seen[0][1]
        assert all(CALLER_VALUE.encode() not in body for url, body in seen[1:])
    finally:
        client.close()
        http_client.close()


def test_login_426_stays_api_error() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(426)

    client, http_client = _login_client(handler)
    with pytest.raises(APIError, match="426") as caught:
        client.login(USERNAME, CALLER_VALUE)
    assert caught.value.status_code == 426
    assert calls == {"count": 1}
    client.close()
    http_client.close()
