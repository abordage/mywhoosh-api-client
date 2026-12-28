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
    FileSessionStore,
    MemorySessionStore,
    RateLimitError,
    ResponseError,
    Session,
    SessionStore,
    SessionStoreError,
    TransportError,
)
from mywhoosh_api_client._activities import ACTIVITIES_PATH
from mywhoosh_api_client._login import LOGIN_PATH, REFRESH_PATH

USERNAME = "rider@example.test"
CALLER_VALUE = "secret-password"
OLD_ACCESS = "old-access"
OLD_REFRESH = "old-refresh"
NEW_ACCESS = "new-access"
NEW_REFRESH = "new-refresh"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"
WHOOSH_ID = "whoosh-secret"
SECRETS = (CALLER_VALUE, OLD_ACCESS, OLD_REFRESH, NEW_ACCESS, NEW_REFRESH, DEVICE_ID, WHOOSH_ID)
STORED = Session(
    device_id=DEVICE_ID,
    access_token=OLD_ACCESS,
    whoosh_id=WHOOSH_ID,
    refresh_token=OLD_REFRESH,
)


def _store(session: Session = STORED) -> MemorySessionStore:
    store = MemorySessionStore()
    store.save(session)
    return store


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    store: SessionStore,
    *,
    credentials: bool = False,
) -> Client:
    return Client(
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        session_store=store,
        username=USERNAME if credentials else None,
        password=CALLER_VALUE if credentials else None,
    )


def _tokens(**changes: object) -> dict[str, object]:
    return {"AccessToken": NEW_ACCESS, "RefreshToken": NEW_REFRESH, **changes}


def _page() -> dict[str, object]:
    return {
        "code": 200,
        "data": {"results": [], "currentPage": 1, "totalPages": 1, "totalCount": 0},
    }


def _assert_no_secrets(text: str) -> None:
    for secret in SECRETS:
        assert secret not in text


def test_refresh_sends_the_refresh_token_and_saves_both_new_tokens(tmp_path: Path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_tokens())

    store = FileSessionStore(tmp_path / "session")
    store.save(STORED)
    _client(handler, store).refresh_session()
    assert len(seen) == 1
    assert seen[0].method == "GET"
    assert str(seen[0].url) == f"https://services.mywhoosh.com{REFRESH_PATH}"
    assert seen[0].headers["Authorization"] == f"Bearer {OLD_REFRESH}"
    assert seen[0].content == b""
    assert FileSessionStore(tmp_path / "session").load() == Session(
        device_id=DEVICE_ID,
        access_token=NEW_ACCESS,
        whoosh_id=WHOOSH_ID,
        refresh_token=NEW_REFRESH,
    )


def test_later_requests_use_the_new_access_token() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == REFRESH_PATH:
            return httpx.Response(200, json=_tokens())
        seen.append(request.headers["Authorization"])
        return httpx.Response(200, json=_page())

    client = _client(handler, _store())
    client.refresh_session()
    client.list_activities()
    assert seen == [f"Bearer {NEW_ACCESS}"]


@pytest.mark.parametrize("missing", [None, ""])
def test_refresh_keeps_the_old_refresh_token_when_none_is_returned(missing: str | None) -> None:
    store = _store()
    _client(
        lambda _request: httpx.Response(200, json=_tokens(RefreshToken=missing)), store
    ).refresh_session()
    loaded = store.load()
    assert loaded is not None
    assert loaded.access_token == NEW_ACCESS
    assert loaded.refresh_token == OLD_REFRESH


def test_refresh_works_without_a_stored_access_token() -> None:
    store = _store(Session(device_id=DEVICE_ID, refresh_token=OLD_REFRESH))
    _client(lambda _request: httpx.Response(200, json=_tokens()), store).refresh_session()
    loaded = store.load()
    assert loaded is not None
    assert loaded.access_token == NEW_ACCESS


@pytest.mark.parametrize("session", [None, Session(device_id=DEVICE_ID, access_token=OLD_ACCESS)])
def test_missing_refresh_token_raises_without_a_request(session: Session | None) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request is expected")

    store = MemorySessionStore()
    if session is not None:
        store.save(session)
    with pytest.raises(AuthenticationError, match="refresh token is missing"):
        _client(handler, store, credentials=True).refresh_session()
    assert store.load() == session


@pytest.mark.parametrize(
    ("response", "error", "message"),
    [
        (httpx.Response(401), AuthenticationError, "refresh token was rejected"),
        (httpx.Response(200, json={"Success": False}), AuthenticationError, "refresh failed"),
        (httpx.Response(500), APIError, "status 500"),
        (httpx.Response(200, content=b"not json"), ResponseError, "not JSON"),
        (httpx.Response(200, json=[NEW_ACCESS]), ResponseError, "not an object"),
        (httpx.Response(200, json={"RefreshToken": NEW_REFRESH}), ResponseError, "incomplete"),
        (httpx.Response(200, json=_tokens(AccessToken="")), ResponseError, "incomplete"),
        (httpx.Response(200, json=_tokens(RefreshToken=1)), ResponseError, "incomplete"),
        (httpx.Response(200, json=_tokens(AccessToken="a\nb")), SessionStoreError, "single"),
    ],
)
def test_failed_refresh_keeps_the_session_and_does_not_log_in(
    response: httpx.Response, error: type[Exception], message: str
) -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return response

    store = _store()
    with pytest.raises(error, match=message) as caught:
        _client(handler, store, credentials=True).refresh_session()
    assert paths == [REFRESH_PATH]
    assert store.load() == STORED
    _assert_no_secrets("".join(traceback.format_exception(caught.value, chain=True)))


def test_rate_limit_is_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", lambda _seconds: None)
    responses = [httpx.Response(429), httpx.Response(200, json=_tokens())]
    store = _store()
    _client(lambda _request: responses.pop(0), store).refresh_session()
    assert responses == []
    loaded = store.load()
    assert loaded is not None
    assert loaded.access_token == NEW_ACCESS


def test_exhausted_rate_limit_keeps_the_session(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", lambda _seconds: None)
    store = _store()
    with pytest.raises(RateLimitError):
        _client(lambda _request: httpx.Response(429), store).refresh_session()
    assert store.load() == STORED


def test_timeout_is_not_retried_and_keeps_the_session() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("timed out", request=request)

    store = _store()
    with pytest.raises(TransportError, match="timed out"):
        _client(handler, store).refresh_session()
    assert calls == 1
    assert store.load() == STORED


def test_closed_client_does_not_refresh() -> None:
    client = _client(lambda _request: httpx.Response(200, json=_tokens()), _store())
    client.close()
    with pytest.raises(TransportError, match="client is closed"):
        client.refresh_session()


def test_rejected_access_token_does_not_start_a_refresh() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(401)

    with pytest.raises(AuthenticationError, match="token was rejected"):
        _client(handler, _store()).list_activities()
    assert paths == [ACTIVITIES_PATH]


@pytest.mark.parametrize(("returned", "stored"), [(NEW_REFRESH, NEW_REFRESH), ("", None)])
def test_login_replaces_the_stored_refresh_token(returned: str, stored: str | None) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == LOGIN_PATH
        return httpx.Response(200, json=_tokens(Success=True, RefreshToken=returned))

    store = _store()
    _client(handler, store).login(USERNAME, CALLER_VALUE)
    loaded = store.load()
    assert loaded is not None
    assert loaded.refresh_token == stored


def test_logout_clears_the_refresh_token() -> None:
    store = _store(Session(device_id=DEVICE_ID, refresh_token=OLD_REFRESH))
    _client(lambda _request: httpx.Response(500), store).logout()
    assert store.load() == Session(device_id=DEVICE_ID)


def test_logs_omit_tokens(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    _client(lambda _request: httpx.Response(200, json=_tokens()), _store()).refresh_session()
    assert REFRESH_PATH in caplog.text
    _assert_no_secrets(caplog.text)


def test_file_keeps_format_version_1(tmp_path: Path) -> None:
    path = tmp_path / "session"
    FileSessionStore(path).save(STORED)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["version"] == 1
    assert payload["refresh_token"] == OLD_REFRESH
