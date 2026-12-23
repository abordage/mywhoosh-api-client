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
    DeviceTrustError,
    ResponseError,
    Session,
    SessionBusyError,
    TransportError,
)
from mywhoosh_api_client._activities import ACTIVITIES_PATH
from mywhoosh_api_client._login import DEVICE_TRUST_MESSAGE, LOGIN_PATH
from mywhoosh_api_client._profile import PROFILE_PATH
from mywhoosh_api_client._session import MemorySessionStore

USERNAME = "rider@example.test"
OTHER_USERNAME = "other@example.test"
CALLER_VALUE = "secret-password"
OTHER_VALUE = "other-secret-password"
ACCESS = "secret-token"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"
WHOOSH_ID = "whoosh-secret"
FTP = 240.0


class _TokenOnlyStore:
    """Keep the device id and token, and drop whoosh_id."""

    def __init__(self) -> None:
        self._session: Session | None = None

    def load(self) -> Session | None:
        return self._session

    def save(self, session: Session) -> None:
        self._session = Session(device_id=session.device_id, access_token=session.access_token)

    def clear(self) -> None:
        self._session = None


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    store: MemorySessionStore | _TokenOnlyStore | None = None,
    token: str | None = ACCESS,
    whoosh_id: str | None = WHOOSH_ID,
    username: str | None = USERNAME,
    password: str | None = CALLER_VALUE,
) -> tuple[Client, httpx.Client, MemorySessionStore | _TokenOnlyStore]:
    session_store = store if store is not None else MemorySessionStore()
    if store is None:
        session_store.save(Session(device_id=DEVICE_ID, access_token=token, whoosh_id=whoosh_id))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client,
        session_store=session_store,
        username=username,
        password=password,
    )
    return client, http_client, session_store


def _login_body(*, whoosh_id: str | None = WHOOSH_ID) -> dict[str, object]:
    body: dict[str, object] = {"Success": True, "AccessToken": ACCESS}
    if whoosh_id is not None:
        body["WhooshId"] = whoosh_id
    return body


def _page() -> dict[str, object]:
    return {
        "error": False,
        "code": 200,
        "message": "ok",
        "display": False,
        "data": {"results": [], "currentPage": 1, "totalPages": 1, "totalCount": 0},
    }


def _profile_body() -> dict[str, object]:
    return {
        "PlayerDataStruct": {
            "PlayerProfileStruct": {
                "Weight": 72.5,
                "HeightCm": 178.0,
                "Gender": 0,
                "PlayerFirstName": "HiddenFirst",
                "PlayerLastName": "HiddenLast",
            },
            "PlayerPersonalStruct": {
                "FtpPlayer": FTP,
                "MaxPower": 800,
                "MaxHeartRate": 180.0,
                "BestPower5Second": 900,
                "BestPower30Second": 700.0,
                "BestPower1Minute": 500,
                "BestPower3Minute": 400.0,
                "BestPower5Minute": 350,
                "BestPower12Minute": 320.0,
                "BestPower20Minute": 300,
                "BestPower30Minute": 280.0,
                "BestPower60Minute": 0.0,
                "TotalKilometers": 12.5,
                "TotalRideTime": 3600.0,
                "TotalElevation": 50.0,
                "TotalCaloriesBurn": 400.0,
                "PlayerLevel": 4,
                "PlayerXP": 10,
                "Coins": 3,
                "Gems": 1,
                "DobDayId": 2,
                "DobMonthId": 3,
                "DobYearId": 1990,
                "AlltimePowerpassport": {
                    "Power6Second": 850.0,
                    "Power30Second": 700.0,
                    "Power3Minute": 400.0,
                    "Power12Minute": 320.0,
                },
            },
        },
        "PlayerGameData": {},
    }


def _assert_no_secrets(text: str) -> None:
    for secret in (USERNAME, OTHER_USERNAME, CALLER_VALUE, OTHER_VALUE, ACCESS, WHOOSH_ID):
        assert secret not in text


@pytest.mark.parametrize(
    ("username", "password", "name"),
    [
        (USERNAME, None, "password"),
        (None, CALLER_VALUE, "username"),
        ("", CALLER_VALUE, "username"),
        (USERNAME, "", "password"),
        (1, CALLER_VALUE, "username"),
        (USERNAME, 1, "password"),
    ],
)
def test_invalid_credentials_raise_value_error_without_the_value(
    username: object,
    password: object,
    name: str,
) -> None:
    with pytest.raises(ValueError, match=name) as caught:
        Client(username=username, password=password)  # type: ignore[arg-type]
    text = str(caught.value)
    assert name in text
    _assert_no_secrets(text)
    assert "1" not in text


def test_client_without_credentials_does_not_log_in() -> None:
    calls = {"login": 0, "list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["list"] += 1
        return httpx.Response(200, json=_page())

    client, http_client, _store = _client(handler, token=None, username=None, password=None)
    with pytest.raises(AuthenticationError, match="token is missing"):
        client.list_activities()
    assert calls == {"login": 0, "list": 0}
    client.close()
    http_client.close()


def test_missing_token_logs_in_once_before_the_call() -> None:
    calls = {"login": 0, "list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["list"] += 1
        assert request.url.path == ACTIVITIES_PATH
        return httpx.Response(200, json=_page())

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID))
    client, http_client, _store = _client(handler, store=store, token=None)
    assert client.list_activities().activities == ()
    assert calls == {"login": 1, "list": 1}
    client.close()
    http_client.close()


def test_missing_whoosh_id_logs_in_once() -> None:
    calls = {"login": 0, "profile": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["profile"] += 1
        return httpx.Response(200, json=_profile_body())

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS))
    client, http_client, _store = _client(handler, store=store)
    assert client.get_profile().ftp_watts == FTP
    assert calls == {"login": 1, "profile": 1}
    client.close()
    http_client.close()


def test_rejected_token_logs_in_once_more() -> None:
    calls = {"login": 0, "list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["list"] += 1
        if calls["list"] == 1:
            return httpx.Response(401)
        return httpx.Response(200, json=_page())

    client, http_client, _store = _client(handler)
    assert client.list_activities().activities == ()
    assert calls == {"login": 1, "list": 2}
    client.close()
    http_client.close()


def test_client_creation_and_has_access_token_send_no_request() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(500)

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID))
    client, http_client, _store = _client(handler, store=store, token=None)
    assert client.has_access_token() is False
    assert calls["count"] == 0
    client.close()
    http_client.close()


def test_invalid_method_argument_does_not_log_in() -> None:
    calls = {"login": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
        return httpx.Response(500)

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID))
    client, http_client, _store = _client(handler, store=store, token=None)
    with pytest.raises(ValueError, match="page"):
        client.list_activities(page=0)
    with pytest.raises(ValueError, match="since"):
        client.iter_activities(since="2026-12-23")  # type: ignore[arg-type]
    assert calls["login"] == 0
    client.close()
    http_client.close()


def test_iter_activities_logs_in_when_the_first_record_is_read() -> None:
    calls = {"login": 0, "list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["list"] += 1
        return httpx.Response(200, json=_page())

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID))
    client, http_client, _store = _client(handler, store=store, token=None)
    pages = client.iter_activities()
    assert calls == {"login": 0, "list": 0}
    assert list(pages) == []
    assert calls == {"login": 1, "list": 1}
    client.close()
    http_client.close()


def test_update_profile_logs_in_at_most_once() -> None:
    calls = {"login": 0, "profile": 0, "put": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        if request.method == "PUT":
            calls["put"] += 1
            return httpx.Response(401)
        calls["profile"] += 1
        if calls["profile"] == 1:
            return httpx.Response(401)
        return httpx.Response(200, json=_profile_body())

    client, http_client, _store = _client(handler)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client.update_profile(ftp_watts=241.0)
    assert calls["login"] == 1
    client.close()
    http_client.close()


def test_failed_auto_login_is_remembered_without_a_second_request() -> None:
    calls = {"login": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json={"Success": False, "Message": "no"})
        return httpx.Response(500)

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID))
    client, http_client, _store = _client(handler, store=store, token=None)
    with pytest.raises(AuthenticationError, match="login failed") as first:
        client.list_activities()
    with pytest.raises(AuthenticationError, match="login failed") as second:
        client.list_activities()
    assert first.value is not second.value
    assert str(first.value) == str(second.value)
    assert calls["login"] == 1
    _assert_no_secrets("".join(traceback.format_exception(second.type, second.value, second.tb)))
    client.close()
    http_client.close()


def test_device_trust_error_is_remembered_without_a_second_request() -> None:
    calls = {"login": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json={"Success": False, "LoginType": 6})
        return httpx.Response(500)

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID))
    client, http_client, _store = _client(handler, store=store, token=None)
    with pytest.raises(DeviceTrustError, match="device approval required") as first:
        client.list_activities()
    with pytest.raises(DeviceTrustError, match="device approval required") as second:
        client.list_activities()
    assert first.value is not second.value
    assert str(first.value) == DEVICE_TRUST_MESSAGE
    assert str(second.value) == DEVICE_TRUST_MESSAGE
    assert calls["login"] == 1
    client.close()
    http_client.close()


def test_session_busy_error_is_not_remembered() -> None:
    calls = {"login": 0, "list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            if calls["login"] == 1:
                return httpx.Response(200, json={"Success": False, "LoginType": 4})
            return httpx.Response(200, json=_login_body())
        calls["list"] += 1
        return httpx.Response(200, json=_page())

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID))
    client, http_client, _store = _client(handler, store=store, token=None)
    with pytest.raises(SessionBusyError, match="open session"):
        client.list_activities()
    assert client.list_activities().activities == ()
    assert calls == {"login": 2, "list": 1}
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    ("login_response", "error_type"),
    [
        (httpx.Response(429), APIError),
        (httpx.Response(500), APIError),
        (httpx.Response(200, content=b"not-json"), ResponseError),
    ],
)
def test_other_auto_login_errors_are_not_remembered(
    login_response: httpx.Response,
    error_type: type[Exception],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", lambda _seconds: None)
    calls = {"login": 0, "list": 0}
    fail_login = {"value": True}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            if fail_login["value"]:
                return login_response
            return httpx.Response(200, json=_login_body())
        calls["list"] += 1
        return httpx.Response(200, json=_page())

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID))
    client, http_client, _store = _client(handler, store=store, token=None)
    with pytest.raises(error_type):
        client.list_activities()
    fail_login["value"] = False
    assert client.list_activities().activities == ()
    assert calls["login"] >= 2
    client.close()
    http_client.close()


def test_transport_error_on_auto_login_is_not_remembered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", lambda _seconds: None)
    calls = {"login": 0, "list": 0}
    fail_login = {"value": True}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            if fail_login["value"]:
                raise httpx.ConnectError("down")
            return httpx.Response(200, json=_login_body())
        calls["list"] += 1
        return httpx.Response(200, json=_page())

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID))
    client, http_client, _store = _client(handler, store=store, token=None)
    with pytest.raises(TransportError):
        client.list_activities()
    fail_login["value"] = False
    assert client.list_activities().activities == ()
    assert calls["login"] >= 2
    client.close()
    http_client.close()


def test_explicit_login_always_sends_and_clears_a_remembered_error() -> None:
    calls = {"login": 0, "list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            if calls["login"] == 1:
                return httpx.Response(200, json={"Success": False, "Message": "no"})
            return httpx.Response(200, json=_login_body())
        calls["list"] += 1
        return httpx.Response(200, json=_page())

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID))
    client, http_client, _store = _client(handler, store=store, token=None)
    with pytest.raises(AuthenticationError, match="login failed"):
        client.list_activities()
    client.login(USERNAME, CALLER_VALUE)
    assert client.list_activities().activities == ()
    assert calls == {"login": 2, "list": 1}
    client.close()
    http_client.close()


def test_successful_login_replaces_credentials_when_the_client_was_created_with_them() -> None:
    seen: list[str] = []
    calls = {"list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            body = json.loads(request.content)
            seen.append(str(body["Username"]))
            return httpx.Response(200, json=_login_body())
        calls["list"] += 1
        if calls["list"] == 1:
            return httpx.Response(401)
        return httpx.Response(200, json=_page())

    client, http_client, _store = _client(handler)
    client.login(OTHER_USERNAME, OTHER_VALUE)
    assert client.list_activities().activities == ()
    assert seen == [OTHER_USERNAME, OTHER_USERNAME]
    client.close()
    http_client.close()


def test_login_does_not_keep_the_password_when_the_client_was_created_without_credentials() -> None:
    calls = {"login": 0, "list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["list"] += 1
        return httpx.Response(401)

    client, http_client, _store = _client(handler, username=None, password=None)
    client.login(USERNAME, CALLER_VALUE)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client.list_activities()
    assert calls == {"login": 1, "list": 1}
    client.close()
    http_client.close()


def test_failed_explicit_login_does_not_change_state() -> None:
    calls = {"login": 0, "list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            if calls["login"] == 1:
                return httpx.Response(200, json={"Success": False, "Message": "no"})
            return httpx.Response(200, json=_login_body())
        calls["list"] += 1
        return httpx.Response(200, json=_page())

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID))
    client, http_client, saved = _client(handler, store=store, token=None)
    with pytest.raises(AuthenticationError, match="login failed"):
        client.login(USERNAME, CALLER_VALUE)
    session = saved.load()
    assert session is not None
    assert session.access_token is None
    assert client.list_activities().activities == ()
    assert calls == {"login": 2, "list": 1}
    client.close()
    http_client.close()


def test_logout_disables_auto_login_until_explicit_login() -> None:
    calls = {"login": 0, "list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["list"] += 1
        return httpx.Response(200, json=_page())

    client, http_client, _store = _client(handler)
    client.logout()
    credentials_after_logout = client._credentials
    assert credentials_after_logout is None
    with pytest.raises(AuthenticationError, match="token is missing"):
        client.list_activities()
    assert calls == {"login": 0, "list": 0}
    client.login(USERNAME, CALLER_VALUE)
    assert client.list_activities().activities == ()
    assert calls == {"login": 1, "list": 1}
    client.close()
    http_client.close()


def test_close_clears_credentials_and_repr_stays_client() -> None:
    calls = {"login": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
        return httpx.Response(500)

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID))
    client, http_client, _store = _client(handler, store=store, token=None)
    assert repr(client) == "Client()"
    _assert_no_secrets(repr(client))
    credentials_before_close = client._credentials
    assert credentials_before_close == (USERNAME, CALLER_VALUE)
    client.close()
    credentials_after_close = client._credentials
    assert credentials_after_close is None
    with pytest.raises(TransportError, match="closed"):
        client.list_activities()
    assert calls["login"] == 0
    http_client.close()


def test_write_is_sent_once_more_after_a_rejected_token() -> None:
    calls = {"login": 0, "profile": 0, "put": 0}
    state = _profile_body()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        if request.method == "PUT":
            calls["put"] += 1
            if calls["put"] == 1:
                return httpx.Response(401)
            personal = state["PlayerDataStruct"]
            assert isinstance(personal, dict)
            nested = personal["PlayerPersonalStruct"]
            assert isinstance(nested, dict)
            nested["FtpPlayer"] = 241.0
            return httpx.Response(200, content=b"")
        calls["profile"] += 1
        assert request.url.path == PROFILE_PATH
        return httpx.Response(200, json=state)

    client, http_client, _store = _client(handler)
    profile = client.update_profile(ftp_watts=241.0)
    assert profile.ftp_watts == 241.0
    assert calls == {"login": 1, "profile": 2, "put": 2}
    client.close()
    http_client.close()


def test_missing_whoosh_id_after_login_does_not_log_in_again() -> None:
    calls = {"login": 0, "profile": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["profile"] += 1
        return httpx.Response(500)

    store = _TokenOnlyStore()
    store.save(Session(device_id=DEVICE_ID))
    client, http_client, _store = _client(handler, store=store, token=None)
    with pytest.raises(AuthenticationError, match="whoosh_id") as caught:
        client.get_profile()
    assert "SessionStore" in str(caught.value)
    assert calls == {"login": 1, "profile": 0}
    client.close()
    http_client.close()


def test_new_client_with_a_live_token_does_not_log_in() -> None:
    calls = {"login": 0, "list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["list"] += 1
        return httpx.Response(200, json=_page())

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS, whoosh_id=WHOOSH_ID))
    first, first_http, _store = _client(handler, store=store)
    first.close()
    first_http.close()
    client, http_client, _store = _client(handler, store=store)
    assert client.list_activities().activities == ()
    assert calls == {"login": 0, "list": 1}
    client.close()
    http_client.close()


def test_auto_login_logs_omit_email_and_password(caplog: pytest.LogCaptureFixture) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            return httpx.Response(200, json={"Success": False, "Message": "no"})
        return httpx.Response(500)

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID))
    client, http_client, _store = _client(handler, store=store, token=None)
    with (
        caplog.at_level(logging.DEBUG, logger="mywhoosh_api_client"),
        pytest.raises(AuthenticationError, match="login failed") as caught,
    ):
        client.list_activities()
    text = "".join(traceback.format_exception(caught.type, caught.value, caught.tb))
    _assert_no_secrets(text)
    _assert_no_secrets(caplog.text)
    _assert_no_secrets(repr(client))
    client.close()
    http_client.close()


def test_profile_426_after_auto_login_is_an_api_error() -> None:
    calls = {"login": 0, "profile": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["profile"] += 1
        return httpx.Response(426)

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID))
    client, http_client, _store = _client(handler, store=store, token=None)
    with pytest.raises(APIError, match="426") as caught:
        client.get_profile()
    assert caught.value.status_code == 426
    assert calls == {"login": 1, "profile": 1}
    client.close()
    http_client.close()


def test_update_profile_write_426_after_auto_login_is_an_api_error() -> None:
    calls = {"login": 0, "profile": 0, "put": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        if request.method == "PUT":
            calls["put"] += 1
            return httpx.Response(426)
        calls["profile"] += 1
        return httpx.Response(200, json=_profile_body())

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID))
    client, http_client, _store = _client(handler, store=store, token=None)
    with pytest.raises(APIError, match="426") as caught:
        client.update_profile(ftp_watts=241.0)
    assert caught.value.status_code == 426
    assert calls == {"login": 1, "profile": 1, "put": 1}
    client.close()
    http_client.close()
