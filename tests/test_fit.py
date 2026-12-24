import gzip
import json
import logging
import traceback
from collections.abc import Callable
from http.cookiejar import CookieJar

import httpx
import pytest

from mywhoosh_api_client import (
    Activity,
    APIError,
    AuthenticationError,
    Client,
    RateLimitError,
    RequestRefusedError,
    ResponseError,
    Session,
    TransportError,
)
from mywhoosh_api_client._activities import DOWNLOAD_PATH
from mywhoosh_api_client._file import MAX_FILE_BYTES
from mywhoosh_api_client._login import LOGIN_PATH
from mywhoosh_api_client._session import MemorySessionStore, SessionStore

USERNAME = "rider@example.test"
CALLER_VALUE = "secret-password"
ACCESS = "secret-token"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"
WHOOSH_ID = "whoosh-secret"
FILE_ID = "file-secret"
FILE_URL = "https://files.example.com/activity.fit?sig=a%2Fb%2Bc%3D"
SIGNED_DETAIL = "signed-url-detail"


def _fit_bytes(*, header_size: int = 14, data: bytes = b"ride") -> bytes:
    header = bytearray(header_size)
    header[0] = header_size
    header[4:8] = len(data).to_bytes(4, "little")
    header[8:12] = b".FIT"
    return bytes(header) + data + b"\x00\x00"


FIT = _fit_bytes()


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


def _activity(**overrides: object) -> Activity:
    payload: dict[str, object] = {"id": "activity-1", "activityFileId": FILE_ID}
    payload.update(overrides)
    return Activity.model_validate(payload)


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    store: SessionStore | None = None,
    username: str | None = None,
    password: str | None = None,
    whoosh_id: str | None = WHOOSH_ID,
    token: str | None = ACCESS,
    http_client: httpx.Client | None = None,
    timeout: httpx.Timeout | float | None = None,
) -> tuple[Client, httpx.Client, SessionStore]:
    session_store = store if store is not None else MemorySessionStore()
    if store is None:
        session_store.save(Session(device_id=DEVICE_ID, access_token=token, whoosh_id=whoosh_id))
    owned = (
        http_client
        if http_client is not None
        else httpx.Client(transport=httpx.MockTransport(handler))
    )
    client = Client(
        http_client=owned,
        session_store=session_store,
        username=username,
        password=password,
        timeout=timeout,
    )
    return client, owned, session_store


def _download_body(url: str = FILE_URL, **overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "error": False,
        "code": 200,
        "message": None,
        "display": False,
        "data": url,
    }
    payload.update(overrides)
    return payload


def _ok_handler(
    seen: dict[str, object] | None = None,
    *,
    file_url: str = FILE_URL,
    fit: bytes = FIT,
    file_status: int = 200,
    file_headers: dict[str, str] | None = None,
) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            if seen is not None:
                seen["download_host"] = request.url.host
                seen["download_auth"] = request.headers.get("Authorization")
                seen["download_body"] = json.loads(request.content)
            return httpx.Response(200, json=_download_body(file_url))
        if seen is not None:
            seen["file_url"] = str(request.url)
            seen["file_auth"] = request.headers.get("Authorization")
            seen["file_cookie"] = request.headers.get("Cookie")
            seen["file_referer"] = request.headers.get("Referer")
            seen["file_encoding"] = request.headers.get("Accept-Encoding")
            seen["file_timeout"] = request.extensions.get("timeout")
            seen["file_user_agent"] = request.headers.get("User-Agent")
        headers = {"Content-Length": str(len(fit))}
        if file_headers is not None:
            headers.update(file_headers)
        return httpx.Response(file_status, headers=headers, content=fit)

    return handler


def test_download_fit_accepts_activity_file_id() -> None:
    seen: dict[str, object] = {}
    client, http_client, _store = _client(_ok_handler(seen))
    payload = client.download_fit(FILE_ID)
    assert payload == FIT
    assert seen["download_body"] == {"key": WHOOSH_ID, "fileId": FILE_ID}
    client.close()
    http_client.close()


def test_download_fit_returns_the_original_bytes() -> None:
    seen: dict[str, object] = {}
    client, http_client, _store = _client(_ok_handler(seen))
    payload = client.download_fit(_activity())
    assert payload == FIT
    assert seen["download_host"] == "service14.mywhoosh.com"
    assert seen["download_auth"] == f"Bearer {ACCESS}"
    assert seen["download_body"] == {"key": WHOOSH_ID, "fileId": FILE_ID}
    assert seen["file_url"] == FILE_URL
    assert seen["file_auth"] is None
    assert seen["file_encoding"] == "identity"
    client.close()
    http_client.close()


def test_download_fit_accepts_a_twelve_byte_header() -> None:
    fit = _fit_bytes(header_size=12)
    client, http_client, _store = _client(_ok_handler(fit=fit))
    assert client.download_fit(_activity()) == fit
    client.close()
    http_client.close()


def test_twelve_byte_header_with_profile_xml_byte_is_accepted() -> None:
    data = b"ride"
    header = bytearray(12)
    header[0] = 12
    header[1] = 0x20
    header[2:4] = (2108).to_bytes(2, "little")
    header[4:8] = len(data).to_bytes(4, "little")
    header[8:12] = b".FIT"
    fit = bytes(header) + data + b"\x00\x00"
    client, http_client, _store = _client(_ok_handler(fit=fit))
    assert client.download_fit(_activity()) == fit
    client.close()
    http_client.close()


def test_each_download_asks_for_a_new_address() -> None:
    calls = {"download": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            calls["download"] += 1
            return httpx.Response(200, json=_download_body())
        return httpx.Response(200, content=FIT)

    client, http_client, _store = _client(handler)
    client.download_fit(_activity())
    client.download_fit(_activity())
    assert calls["download"] == 2
    client.close()
    http_client.close()


def test_missing_file_id_does_not_send_a_request() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(500)

    client, http_client, _store = _client(handler)
    with pytest.raises(ValueError, match="activity_file_id"):
        client.download_fit(_activity(activityFileId=""))
    with pytest.raises(ValueError, match="activity_file_id"):
        client.download_fit(_activity(activityFileId=None))
    with pytest.raises(ValueError, match="activity_file_id"):
        client.download_fit("")
    with pytest.raises(ValueError, match="Activity or activity_file_id"):
        client.download_fit(1)  # type: ignore[arg-type]
    assert calls["count"] == 0
    client.close()
    http_client.close()


def test_missing_token_does_not_send_a_request() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(500)

    client, http_client, _store = _client(handler, token=None)
    with pytest.raises(ValueError, match="activity_file_id"):
        client.download_fit("")
    with pytest.raises(AuthenticationError, match="token is missing"):
        client.download_fit(_activity())
    assert calls["count"] == 0
    client.close()
    http_client.close()


def test_missing_whoosh_id_does_not_send_a_request_or_relogin() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(500)

    client, http_client, _store = _client(handler, whoosh_id=None)
    with pytest.raises(AuthenticationError, match="whoosh_id") as caught:
        client.download_fit(_activity())
    text = str(caught.value)
    assert "SessionStore" in text
    assert "log in again" in text
    assert calls["count"] == 0
    client.close()
    http_client.close()


def test_store_that_drops_whoosh_id_cannot_download_after_login() -> None:
    store = _TokenOnlyStore()
    calls = {"download": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            return httpx.Response(
                200,
                json={"Success": True, "AccessToken": ACCESS, "WhooshId": WHOOSH_ID},
            )
        calls["download"] += 1
        return httpx.Response(200, json=_download_body())

    client, http_client, _store = _client(handler, store=store)
    client.login(USERNAME, CALLER_VALUE)
    with pytest.raises(AuthenticationError, match="whoosh_id"):
        client.download_fit(_activity())
    assert calls["download"] == 0
    client.close()
    http_client.close()


def test_login_without_whoosh_id_clears_the_previous_value() -> None:
    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS, whoosh_id=WHOOSH_ID))

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"Success": True, "AccessToken": ACCESS})

    client, http_client, _store = _client(handler, store=store)
    client.login(USERNAME, CALLER_VALUE)
    loaded = store.load()
    assert loaded is not None
    assert loaded.whoosh_id is None
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "url",
    [
        "http://files.example.com/activity.fit",
        "https://files.example.com:444/activity.fit",
        "https://user:pass@files.example.com/activity.fit",
        "https://127.0.0.1/activity.fit",
        "https://127.0.0.1./activity.fit",
        "https://127.1/activity.fit",
        "https://2130706433/activity.fit",
        "https://0x7f.0.0.1/activity.fit",
        "https://[::1]/activity.fit",
        "https://localhost/activity.fit",
        "https://cdn.localhost/activity.fit",
        "https://files.example.com/activity.fit\x00",
        "https://xn--/",
    ],
)
def test_rejected_file_url_does_not_get_the_file(url: str) -> None:
    calls = {"file": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json=_download_body(url))
        calls["file"] += 1
        return httpx.Response(200, content=FIT)

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="file URL is not allowed") as caught:
        client.download_fit(_activity())
    text = "".join(traceback.format_exception(caught.type, caught.value, caught.tb))
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    assert url not in text
    assert "files.example.com" not in str(caught.value)
    assert "InvalidURL" not in text
    assert "IDNAError" not in text
    assert calls["file"] == 0
    client.close()
    http_client.close()


def test_injected_client_settings_do_not_reach_the_file_host() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "service14.mywhoosh.com":
            return httpx.Response(200, json=_download_body())
        seen["url"] = str(request.url)
        seen["authorization"] = request.headers.get("Authorization")
        seen["referer"] = request.headers.get("Referer")
        seen["cookie"] = request.headers.get("Cookie")
        seen["timeout"] = request.extensions.get("timeout")
        return httpx.Response(
            200,
            headers={"Set-Cookie": "file=1", "Content-Length": str(len(FIT))},
            content=FIT,
        )

    http_client = httpx.Client(
        transport=httpx.MockTransport(handler),
        headers={"Authorization": "Bearer injected", "Referer": "https://example.com"},
        cookies={"sid": "abc"},
        params={"x": "1"},
        auth=("user", "pass"),
        timeout=5.0,
    )
    client, _owned, _store = _client(handler, http_client=http_client, timeout=30.0)
    assert client.download_fit(_activity()) == FIT
    assert seen["url"] == FILE_URL
    assert seen["authorization"] is None
    assert seen["referer"] is None
    assert seen["cookie"] is None
    timeout = seen["timeout"]
    assert isinstance(timeout, dict)
    assert timeout["read"] == 30.0
    assert dict(http_client.cookies) == {"sid": "abc"}
    client.close()
    http_client.close()


def test_custom_cookie_jar_stays_the_same_object() -> None:
    jar = CookieJar()
    http_client = httpx.Client(transport=httpx.MockTransport(_ok_handler()), cookies=jar)
    client, _owned, _store = _client(_ok_handler(), http_client=http_client)
    assert client.download_fit(_activity()) == FIT
    assert http_client.cookies.jar is jar
    client.close()
    http_client.close()


def test_cookie_added_for_another_host_during_download_is_kept() -> None:
    http_client: httpx.Client

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json=_download_body())
        http_client.cookies.set("other", "kept", domain="other.example.com", path="/")
        return httpx.Response(
            200,
            headers={"Set-Cookie": "file=1", "Content-Length": str(len(FIT))},
            content=FIT,
        )

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client, _owned, _store = _client(handler, http_client=http_client)
    assert client.download_fit(_activity()) == FIT
    names = {(cookie.domain, cookie.name, cookie.value) for cookie in http_client.cookies.jar}
    assert ("other.example.com", "other", "kept") in names
    assert all(cookie.name != "file" for cookie in http_client.cookies.jar)
    client.close()
    http_client.close()


def test_file_response_does_not_delete_a_user_cookie() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json=_download_body())
        return httpx.Response(
            200,
            headers={
                "Set-Cookie": "sid=; Max-Age=0; Path=/",
                "Content-Length": str(len(FIT)),
            },
            content=FIT,
        )

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    http_client.cookies.set("sid", "abc", domain="files.example.com", path="/")
    client, _owned, _store = _client(handler, http_client=http_client)
    assert client.download_fit(_activity()) == FIT
    values = {(cookie.domain, cookie.name, cookie.value) for cookie in http_client.cookies.jar}
    assert ("files.example.com", "sid", "abc") in values
    client.close()
    http_client.close()


def test_gzip_file_with_compressed_content_length_is_accepted() -> None:
    compressed = gzip.compress(FIT)
    calls = {"file": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json=_download_body())
        calls["file"] += 1
        return httpx.Response(
            200,
            headers={
                "Content-Encoding": "gzip",
                "Content-Length": str(len(compressed)),
            },
            content=compressed,
        )

    client, http_client, _store = _client(handler)
    assert client.download_fit(_activity()) == FIT
    assert calls["file"] == 1
    client.close()
    http_client.close()


def test_file_host_403_is_an_api_error_without_relogin() -> None:
    calls = {"login": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(
                200,
                json={"Success": True, "AccessToken": ACCESS, "WhooshId": WHOOSH_ID},
            )
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json=_download_body())
        return httpx.Response(403)

    client, http_client, store = _client(
        handler, username=USERNAME, password=CALLER_VALUE, token=None
    )
    store.save(Session(device_id=DEVICE_ID))
    client.login(USERNAME, CALLER_VALUE)
    with pytest.raises(APIError, match="403") as caught:
        client.download_fit(_activity())
    assert caught.value.status_code == 403
    assert calls["login"] == 1
    client.close()
    http_client.close()


def test_redirect_is_not_followed() -> None:
    calls = {"file": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json=_download_body())
        calls["file"] += 1
        return httpx.Response(302, headers={"Location": "https://files.example.com/other.fit"})

    client, http_client, _store = _client(handler)
    with pytest.raises(APIError, match="302"):
        client.download_fit(_activity())
    assert calls["file"] == 1
    client.close()
    http_client.close()


def test_download_error_flag_does_not_read_the_address() -> None:
    calls = {"file": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(
                200,
                json=_download_body(error=True, code=500, data=FILE_URL),
            )
        calls["file"] += 1
        return httpx.Response(200, content=FIT)

    client, http_client, _store = _client(handler)
    with pytest.raises(RequestRefusedError, match="code 500") as caught:
        client.download_fit(_activity())
    assert FILE_URL not in str(caught.value)
    assert calls["file"] == 0
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "body",
    [
        {"error": False, "code": 200, "message": None, "data": None},
        {"error": False, "code": 200, "message": None, "data": 1},
        {"error": False, "code": 200, "message": None},
    ],
)
def test_download_response_without_a_string_address_fails(body: dict[str, object]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json=body)
        return httpx.Response(200, content=FIT)

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="data:str_type"):
        client.download_fit(_activity())
    client.close()
    http_client.close()


def test_gpx_body_is_rejected() -> None:
    gpx = b"<?xml version='1.0'?><gpx></gpx>"
    client, http_client, _store = _client(_ok_handler(fit=gpx))
    with pytest.raises(ResponseError, match="not FIT"):
        client.download_fit(_activity())
    client.close()
    http_client.close()


def test_truncated_fit_is_rejected_without_retry() -> None:
    calls = {"file": 0}
    broken = FIT[:-3]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json=_download_body())
        calls["file"] += 1
        return httpx.Response(200, content=broken)

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="length"):
        client.download_fit(_activity())
    assert calls["file"] == 1
    client.close()
    http_client.close()


def test_content_length_over_limit_does_not_read_the_body() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json=_download_body())
        return httpx.Response(
            200,
            headers={"Content-Length": str(MAX_FILE_BYTES + 1)},
            content=FIT,
        )

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="too large"):
        client.download_fit(_activity())
    client.close()
    http_client.close()


def test_short_body_is_retried_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mywhoosh_api_client._file._sleep", lambda _seconds: None)
    calls = {"file": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json=_download_body())
        calls["file"] += 1
        if calls["file"] == 1:
            return httpx.Response(
                200,
                headers={"Content-Length": str(len(FIT))},
                content=FIT[:-1],
            )
        return httpx.Response(200, content=FIT)

    client, http_client, _store = _client(handler)
    assert client.download_fit(_activity()) == FIT
    assert calls["file"] == 2
    client.close()
    http_client.close()


def test_file_timeout_is_retried_and_detached(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mywhoosh_api_client._file._sleep", lambda _seconds: None)
    calls = {"file": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json=_download_body())
        calls["file"] += 1
        raise httpx.ReadTimeout(SIGNED_DETAIL)

    client, http_client, _store = _client(handler)
    with pytest.raises(TransportError, match="timed out") as caught:
        client.download_fit(_activity())
    text = "".join(traceback.format_exception(caught.type, caught.value, caught.tb))
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    assert SIGNED_DETAIL not in text
    assert FILE_URL not in text
    assert "files.example.com" not in text
    assert calls["file"] == 3
    client.close()
    http_client.close()


def test_file_logs_omit_the_address(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client, http_client, _store = _client(_ok_handler())
    with caplog.at_level(logging.DEBUG, logger="mywhoosh_api_client"):
        client.download_fit(_activity())
    assert "files.example.com" not in caplog.text
    assert "activity.fit" not in caplog.text
    assert "sig=" not in caplog.text
    assert WHOOSH_ID not in caplog.text
    assert FILE_ID not in caplog.text
    assert ACCESS not in caplog.text
    client.close()
    http_client.close()


def test_download_fit_fails_when_closed() -> None:
    client, http_client, _store = _client(_ok_handler())
    client.close()
    with pytest.raises(TransportError, match="closed"):
        client.download_fit(_activity())
    http_client.close()


def test_empty_whoosh_id_from_login_is_stored_as_missing() -> None:
    store = MemorySessionStore()

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"Success": True, "AccessToken": ACCESS, "WhooshId": ""},
        )

    client, http_client, _store = _client(handler, store=store)
    result = client.login(USERNAME, CALLER_VALUE)
    loaded = store.load()
    assert result.whoosh_id is None
    assert loaded is not None
    assert loaded.whoosh_id is None
    client.close()
    http_client.close()


def test_logout_clears_whoosh_id_when_the_token_is_already_gone() -> None:
    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, whoosh_id=WHOOSH_ID))
    client, http_client, _store = _client(lambda _request: httpx.Response(500), store=store)
    client.logout()
    loaded = store.load()
    assert loaded is not None
    assert loaded.device_id == DEVICE_ID
    assert loaded.whoosh_id is None
    client.close()
    http_client.close()


def test_download_401_logs_in_again_when_reauth_is_on() -> None:
    calls = {"login": 0, "download": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(
                200,
                json={"Success": True, "AccessToken": ACCESS, "WhooshId": WHOOSH_ID},
            )
        if request.url.path == DOWNLOAD_PATH:
            calls["download"] += 1
            if calls["download"] == 1:
                return httpx.Response(401)
            return httpx.Response(200, json=_download_body())
        return httpx.Response(200, content=FIT)

    client, http_client, store = _client(
        handler, username=USERNAME, password=CALLER_VALUE, token=None
    )
    store.save(Session(device_id=DEVICE_ID))
    client.login(USERNAME, CALLER_VALUE)
    assert client.download_fit(_activity()) == FIT
    assert calls == {"login": 2, "download": 2}
    client.close()
    http_client.close()


def test_download_body_401_after_reauth_still_rejects_the_token() -> None:
    calls = {"login": 0, "download": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(
                200,
                json={"Success": True, "AccessToken": ACCESS, "WhooshId": WHOOSH_ID},
            )
        if request.url.path == DOWNLOAD_PATH:
            calls["download"] += 1
            return httpx.Response(200, json=_download_body(code=401))
        return httpx.Response(200, content=FIT)

    client, http_client, store = _client(
        handler, username=USERNAME, password=CALLER_VALUE, token=None
    )
    store.save(Session(device_id=DEVICE_ID))
    client.login(USERNAME, CALLER_VALUE)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client.download_fit(_activity())
    assert calls == {"login": 2, "download": 2}
    client.close()
    http_client.close()


def test_download_body_401_without_reauth_is_rejected() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json=_download_body(code=401))
        return httpx.Response(200, content=FIT)

    client, http_client, _store = _client(handler)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client.download_fit(_activity())
    client.close()
    http_client.close()


def test_download_error_without_code_fails() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json={"error": True, "message": None, "data": FILE_URL})
        return httpx.Response(200, content=FIT)

    client, http_client, _store = _client(handler)
    with pytest.raises(RequestRefusedError, match="download response failed"):
        client.download_fit(_activity())
    client.close()
    http_client.close()


def test_download_unexpected_code_fails() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json=_download_body(code=500))
        return httpx.Response(200, content=FIT)

    client, http_client, _store = _client(handler)
    with pytest.raises(RequestRefusedError, match="code 500"):
        client.download_fit(_activity())
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "payload",
    [
        b"short",
        bytes([16]) + b"\x00" * 20,
        bytes([14]) + b"\x00" * 20,
    ],
)
def test_non_fit_bytes_are_rejected(payload: bytes) -> None:
    client, http_client, _store = _client(_ok_handler(fit=payload))
    with pytest.raises(ResponseError, match="not FIT"):
        client.download_fit(_activity())
    client.close()
    http_client.close()


def test_streamed_file_over_limit_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mywhoosh_api_client._file.MAX_FILE_BYTES", 16)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json=_download_body())
        return httpx.Response(200, content=FIT)

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="too large"):
        client.download_fit(_activity())
    client.close()
    http_client.close()


def test_invalid_content_length_is_ignored() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json=_download_body())
        return httpx.Response(200, headers={"Content-Length": "nope"}, content=FIT)

    client, http_client, _store = _client(handler)
    assert client.download_fit(_activity()) == FIT
    client.close()
    http_client.close()


def test_file_429_raises_rate_limit_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json=_download_body())
        return httpx.Response(429, headers={"Retry-After": "0"})

    client, http_client, _store = _client(handler)
    with pytest.raises(RateLimitError) as caught:
        client.download_fit(_activity())
    assert caught.value.status_code == 429
    client.close()
    http_client.close()


def test_file_503_is_retried_then_succeeds() -> None:
    calls = {"file": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json=_download_body())
        calls["file"] += 1
        if calls["file"] == 1:
            return httpx.Response(503, headers={"Retry-After": "0"})
        return httpx.Response(200, content=FIT)

    client, http_client, _store = _client(handler)
    assert client.download_fit(_activity()) == FIT
    assert calls["file"] == 2
    client.close()
    http_client.close()


def test_other_file_http_error_is_wrapped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json=_download_body())
        raise httpx.DecodingError(SIGNED_DETAIL)

    client, http_client, _store = _client(handler)
    with pytest.raises(TransportError, match="request failed") as caught:
        client.download_fit(_activity())
    text = "".join(traceback.format_exception(caught.type, caught.value, caught.tb))
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    assert SIGNED_DETAIL not in text
    client.close()
    http_client.close()


def test_file_retry_wait_over_limit_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mywhoosh_api_client._file.MAX_RETRY_WAIT_SECONDS", 0.1)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json=_download_body())
        raise httpx.ConnectError(SIGNED_DETAIL)

    client, http_client, _store = _client(handler)
    with pytest.raises(TransportError, match="retry wait exceeds limit") as caught:
        client.download_fit(_activity())
    assert SIGNED_DETAIL not in str(caught.value)
    client.close()
    http_client.close()


def test_file_429_retry_wait_over_limit_raises_rate_limit_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("mywhoosh_api_client._file._sleep", lambda _seconds: None)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json=_download_body())
        return httpx.Response(429, headers={"Retry-After": "3600"})

    client, http_client, _store = _client(handler)
    with pytest.raises(RateLimitError, match="retry wait exceeds limit"):
        client.download_fit(_activity())
    client.close()
    http_client.close()


def test_download_426_stays_api_error() -> None:
    calls = {"download": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DOWNLOAD_PATH:
            calls["download"] += 1
            return httpx.Response(426)
        return httpx.Response(200, content=FIT)

    client, http_client, _store = _client(handler)
    with pytest.raises(APIError, match="426") as caught:
        client.download_fit(_activity())
    assert caught.value.status_code == 426
    assert calls == {"download": 1}
    client.close()
    http_client.close()
