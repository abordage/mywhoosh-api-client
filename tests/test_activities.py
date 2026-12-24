import json
import logging
import traceback
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from mywhoosh_api_client import (
    Activity,
    ActivityPage,
    APIError,
    AuthenticationError,
    Client,
    RequestRefusedError,
    ResponseError,
    Session,
    SessionBusyError,
    SportType,
    TransportError,
)
from mywhoosh_api_client._activities import ACTIVITIES_PATH
from mywhoosh_api_client._login import LOGIN_PATH
from mywhoosh_api_client._session import MemorySessionStore

USERNAME = "rider@example.test"
CALLER_VALUE = "secret-password"
ACCESS = "secret-token"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"
ACTIVITY_ID = "00000000-0000-0000-0000-000000000001"
TITLE = "Morning ride"
ROUTE = "Secret route"
STARTED = "2026-12-22T10:00:00Z"
CREATED = "2026-12-22T10:05:00+00:00"


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    username: str | None = None,
    password: str | None = None,
    token: str | None = ACCESS,
) -> tuple[Client, httpx.Client, MemorySessionStore]:
    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=token))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client,
        session_store=store,
        username=username,
        password=password,
    )
    return client, http_client, store


def _record(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "id": ACTIVITY_ID,
        "title": TITLE,
        "type": "ride",
        "sportType": "cycling",
        "routeName": ROUTE,
        "startDatetime": STARTED,
        "createdAt": CREATED,
        "distance": 12.5,
        "rideDuration": "01:02:03.456",
        "activityFileId": "file-secret",
    }
    payload.update(overrides)
    return payload


def _page(
    records: list[object] | None = None,
    *,
    error: bool = False,
    code: int = 200,
    message: str = "secret-status-message",
    data: dict[str, object] | None = None,
) -> dict[str, object]:
    if data is None:
        data = {
            "results": [_record()] if records is None else records,
            "currentPage": 1,
            "totalPages": 1,
            "totalCount": 1,
        }
    return {
        "error": error,
        "code": code,
        "message": message,
        "display": False,
        "data": data,
    }


def _login_body() -> dict[str, object]:
    return {
        "Success": True,
        "AccessToken": ACCESS,
        "WhooshId": "00000000-0000-0000-0000-000000000001",
    }


def test_list_activities_reads_one_page_newest_first() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["host"] = request.url.host
        seen["path"] = request.url.path
        seen["authorization"] = request.headers.get("Authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_page())

    client, http_client, _store = _client(handler)
    page = client.list_activities()
    assert isinstance(page, ActivityPage)
    assert page.current_page == 1
    assert page.total_pages == 1
    assert page.total_count == 1
    assert len(page.activities) == 1
    activity = page.activities[0]
    assert isinstance(activity, Activity)
    assert activity.id == ACTIVITY_ID
    assert activity.title == TITLE
    assert activity.type == "ride"
    assert activity.sport_type is SportType.CYCLING
    assert activity.route_name == ROUTE
    assert activity.started_at == datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
    assert activity.created_at == datetime(2026, 12, 22, 10, 5, tzinfo=UTC)
    assert activity.distance_km == 12.5
    assert activity.duration == timedelta(hours=1, minutes=2, seconds=3, milliseconds=456)
    assert not hasattr(activity, "distance")
    assert not hasattr(activity, "activityFileId")
    assert activity.activity_file_id == "file-secret"
    assert "file-secret" not in repr(activity)
    assert activity.average_power_watts is None
    assert activity.average_heart_rate_bpm is None
    assert activity.elevation_m is None
    assert not hasattr(activity, "watt")
    assert not hasattr(activity, "heartrate")
    assert not hasattr(activity, "elevation")
    assert seen["host"] == "service14.mywhoosh.com"
    assert seen["path"] == ACTIVITIES_PATH
    assert seen["authorization"] == f"Bearer {ACCESS}"
    assert seen["body"] == {"page": 1, "limit": 20, "sortDate": "DESC"}
    assert TITLE not in repr(activity)
    assert ROUTE not in repr(activity)
    assert STARTED not in repr(activity)
    assert repr(activity) == f"Activity(id={ACTIVITY_ID!r})"
    assert str(activity) == f"id={ACTIVITY_ID!r}"
    client.close()
    http_client.close()


def test_list_activities_accepts_page_and_limit() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_page([]))

    client, http_client, _store = _client(handler)
    page = client.list_activities(page=2, limit=5)
    assert page.activities == ()
    assert seen["body"] == {"page": 2, "limit": 5, "sortDate": "DESC"}
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"page": True}, "page"),
        ({"limit": True}, "limit"),
        ({"page": 0}, "page"),
        ({"limit": 0}, "limit"),
        ({"page": -1}, "page"),
        ({"limit": 1.5}, "limit"),
    ],
)
def test_list_activities_rejects_invalid_page_and_limit(
    kwargs: dict[str, object],
    match: str,
) -> None:
    client, http_client, _store = _client(lambda _request: httpx.Response(500))
    with pytest.raises(ValueError, match=match):
        client.list_activities(**kwargs)  # type: ignore[arg-type]
    client.close()
    http_client.close()


def test_list_activities_requires_keyword_arguments() -> None:
    client, http_client, _store = _client(lambda _request: httpx.Response(500))
    with pytest.raises(TypeError):
        client.list_activities(1, 20)  # type: ignore[call-arg]
    client.close()
    http_client.close()


def test_missing_token_does_not_send_a_request() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(200, json=_page())

    client, http_client, _store = _client(handler, token=None)
    with pytest.raises(AuthenticationError, match="token is missing"):
        client.list_activities()
    assert calls["count"] == 0
    client.close()
    http_client.close()


def test_has_access_token_reports_store_without_returning_the_token() -> None:
    client, http_client, store = _client(lambda _request: httpx.Response(500), token=None)
    assert client.has_access_token() is False
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS))
    assert client.has_access_token() is True
    assert ACCESS not in repr(client)
    client.logout()
    assert client.has_access_token() is False
    client.close()
    http_client.close()


def test_empty_results_are_a_successful_page() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_page(
                data={"results": [], "currentPage": 2, "totalPages": 2, "totalCount": 10},
            ),
        )

    client, http_client, _store = _client(handler)
    page = client.list_activities(page=2)
    assert page.activities == ()
    assert page.current_page == 2
    client.close()
    http_client.close()


def test_missing_page_counters_stay_none() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_page(data={"results": [_record()]}))

    client, http_client, _store = _client(handler)
    page = client.list_activities()
    assert page.current_page is None
    assert page.total_pages is None
    assert page.total_count is None
    client.close()
    http_client.close()


def test_optional_fields_may_be_absent() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_page([{"id": ACTIVITY_ID}]))

    client, http_client, _store = _client(handler)
    activity = client.list_activities().activities[0]
    assert activity.id == ACTIVITY_ID
    assert activity.title is None
    assert activity.started_at is None
    assert activity.distance_km is None
    assert activity.duration is None
    client.close()
    http_client.close()


def test_error_flag_raises_request_refused_error_without_server_message() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_page(error=True, code=500))

    client, http_client, _store = _client(handler)
    with pytest.raises(RequestRefusedError, match="code 500") as caught:
        client.list_activities()
    assert caught.value.code == 500
    text = "".join(traceback.format_exception(caught.type, caught.value, caught.tb))
    assert "secret-status-message" not in text
    assert TITLE not in text
    client.close()
    http_client.close()


def test_missing_results_raises_response_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_page(data={"currentPage": 1}))

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match=r"data\.results"):
        client.list_activities()
    client.close()
    http_client.close()


def test_non_json_activities_response_raises_response_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not-json-secret")

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="not JSON") as caught:
        client.list_activities()
    assert "not-json-secret" not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    client.close()
    http_client.close()


def test_naive_datetime_becomes_none_without_values(
    caplog: pytest.LogCaptureFixture,
) -> None:
    hidden_title = "hidden-naive-title"

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_page([_record(title=hidden_title, startDatetime="2026-12-22T10:00:00")]),
        )

    client, http_client, _store = _client(handler)
    with caplog.at_level(logging.WARNING, logger="mywhoosh_api_client"):
        activity = client.list_activities().activities[0]
    assert activity.id == ACTIVITY_ID
    assert activity.title == hidden_title
    assert activity.started_at is None
    assert activity.created_at == datetime(2026, 12, 22, 10, 5, tzinfo=UTC)
    assert "started_at" in caplog.text
    assert hidden_title not in caplog.text
    assert "2026-12-22T10:00:00" not in caplog.text
    assert ACTIVITY_ID not in caplog.text
    client.close()
    http_client.close()


def test_null_distance_and_duration_become_none() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_page([_record(distance=None, rideDuration=None)]),
        )

    client, http_client, _store = _client(handler)
    activity = client.list_activities().activities[0]
    assert activity.distance_km is None
    assert activity.duration is None
    client.close()
    http_client.close()


def test_zero_distance_and_duration_are_kept() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_page([_record(distance=0, rideDuration="00:00:00")]),
        )

    client, http_client, _store = _client(handler)
    activity = client.list_activities().activities[0]
    assert activity.distance_km == 0.0
    assert activity.duration == timedelta(0)
    client.close()
    http_client.close()


def test_integer_distance_becomes_float() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_page([_record(distance=12)]))

    client, http_client, _store = _client(handler)
    activity = client.list_activities().activities[0]
    assert activity.distance_km == 12.0
    client.close()
    http_client.close()


def test_duration_without_fraction_is_accepted() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_page([_record(rideDuration="01:02:03")]))

    client, http_client, _store = _client(handler)
    activity = client.list_activities().activities[0]
    assert activity.duration == timedelta(hours=1, minutes=2, seconds=3)
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "distance",
    [True, "12.5", "hidden-distance", -1],
)
def test_invalid_distance_becomes_none_without_values(
    distance: object, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_page([_record(distance=distance)]))

    client, http_client, _store = _client(handler)
    with caplog.at_level(logging.WARNING, logger="mywhoosh_api_client"):
        activity = client.list_activities().activities[0]
    assert activity.id == ACTIVITY_ID
    assert activity.title == TITLE
    assert activity.distance_km is None
    assert activity.duration == timedelta(hours=1, minutes=2, seconds=3, milliseconds=456)
    assert "distance_km" in caplog.text
    assert "12.5" not in caplog.text
    assert "hidden-distance" not in caplog.text
    assert TITLE not in caplog.text
    client.close()
    http_client.close()


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_distance_becomes_none_without_values(
    token: str, caplog: pytest.LogCaptureFixture
) -> None:
    body = (
        '{"error":false,"code":200,"data":{"results":[{"id":"'
        + ACTIVITY_ID
        + '","title":"'
        + TITLE
        + '","distance":'
        + token
        + "}]}}"
    )

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body.encode())

    client, http_client, _store = _client(handler)
    with caplog.at_level(logging.WARNING, logger="mywhoosh_api_client"):
        activity = client.list_activities().activities[0]
    assert activity.distance_km is None
    assert activity.title == TITLE
    assert token not in caplog.text
    assert TITLE not in caplog.text
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "duration",
    [3600, "95", "1:75:00", "01:75:00", "not-a-duration"],
)
def test_invalid_duration_becomes_none_without_values(
    duration: object, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_page([_record(rideDuration=duration)]))

    client, http_client, _store = _client(handler)
    with caplog.at_level(logging.WARNING, logger="mywhoosh_api_client"):
        activity = client.list_activities().activities[0]
    assert activity.duration is None
    assert activity.distance_km == 12.5
    assert "duration" in caplog.text
    assert "3600" not in caplog.text
    assert "95" not in caplog.text
    assert "1:75:00" not in caplog.text
    assert "01:75:00" not in caplog.text
    assert "not-a-duration" not in caplog.text
    assert TITLE not in caplog.text
    client.close()
    http_client.close()


def test_overflowing_distance_becomes_none_without_values(
    caplog: pytest.LogCaptureFixture,
) -> None:
    digits = "9" * 401
    body = (
        '{"error":false,"code":200,"data":{"results":[{"id":"'
        + ACTIVITY_ID
        + '","title":"'
        + TITLE
        + '","distance":'
        + digits
        + "}]}}"
    )

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body.encode())

    client, http_client, _store = _client(handler)
    with caplog.at_level(logging.WARNING, logger="mywhoosh_api_client"):
        activity = client.list_activities().activities[0]
    assert activity.distance_km is None
    assert digits not in caplog.text
    assert TITLE not in caplog.text
    client.close()
    http_client.close()


def test_overflowing_duration_becomes_none_without_values(
    caplog: pytest.LogCaptureFixture,
) -> None:
    duration = ("9" * 20) + ":00:00"

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_page([_record(rideDuration=duration)]))

    client, http_client, _store = _client(handler)
    with caplog.at_level(logging.WARNING, logger="mywhoosh_api_client"):
        activity = client.list_activities().activities[0]
    assert activity.duration is None
    assert duration not in caplog.text
    assert TITLE not in caplog.text
    client.close()
    http_client.close()


def test_huge_json_integer_raises_response_error_without_values() -> None:
    digits = "8" * 5000
    body = '{"error":false,"code":200,"data":{"results":[]},"n":' + digits + "}"

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body.encode())

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="not JSON") as caught:
        client.list_activities()
    text = "".join(traceback.format_exception(caught.type, caught.value, caught.tb))
    assert digits not in text
    assert caught.value.__cause__ is None
    client.close()
    http_client.close()


def test_deeply_nested_json_raises_response_error_without_values() -> None:
    marker = "nested-secret-marker"
    body = ('{"k":' * 200000) + '"' + marker + '"' + ("}" * 200000)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body.encode())

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError) as caught:
        client.list_activities()
    text = "".join(traceback.format_exception(caught.type, caught.value, caught.tb))
    assert marker not in text
    assert caught.value.__cause__ is None
    client.close()
    http_client.close()


def test_one_invalid_record_fails_the_whole_page() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_page([_record(), {"title": TITLE}]),
        )

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="incomplete") as caught:
        client.list_activities()
    text = "".join(traceback.format_exception(caught.type, caught.value, caught.tb))
    assert TITLE not in text
    client.close()
    http_client.close()


def test_http_426_stays_api_error() -> None:
    calls = {"list": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["list"] += 1
        return httpx.Response(426)

    client, http_client, _store = _client(handler)
    with pytest.raises(APIError, match="426") as caught:
        client.list_activities()
    assert caught.value.status_code == 426
    assert calls == {"list": 1}
    client.close()
    http_client.close()


def test_http_401_without_reauth_does_not_log_in_again() -> None:
    calls = {"login": 0, "list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["list"] += 1
        return httpx.Response(401)

    client, http_client, _store = _client(handler)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client.list_activities()
    assert calls == {"login": 0, "list": 1}
    client.close()
    http_client.close()


def test_body_401_is_treated_as_rejected_token() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_page(code=401, error=True))

    client, http_client, _store = _client(handler)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client.list_activities()
    client.close()
    http_client.close()


def test_body_401_with_reauth_logs_in_once_more() -> None:
    calls = {"login": 0, "list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["list"] += 1
        if calls["list"] == 1:
            return httpx.Response(200, json=_page(code=401))
        return httpx.Response(200, json=_page())

    client, http_client, store = _client(
        handler, username=USERNAME, password=CALLER_VALUE, token=None
    )
    store.save(Session(device_id=DEVICE_ID))
    client.login(USERNAME, CALLER_VALUE)
    page = client.list_activities()
    assert len(page.activities) == 1
    assert calls == {"login": 2, "list": 2}
    client.close()
    http_client.close()


def test_list_retries_503_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    calls = {"count": 0}
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", sleeps.append)

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(503)
        return httpx.Response(200, json=_page())

    client, http_client, _store = _client(handler)
    page = client.list_activities()
    assert len(page.activities) == 1
    assert calls["count"] == 2
    assert sleeps == [0.5]
    client.close()
    http_client.close()


def test_list_retries_connection_error(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"count": 0}
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", lambda _seconds: None)

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json=_page())

    client, http_client, _store = _client(handler)
    page = client.list_activities()
    assert len(page.activities) == 1
    assert calls["count"] == 2
    client.close()
    http_client.close()


def test_login_still_does_not_retry_503() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(503)

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(http_client=http_client)
    with pytest.raises(APIError, match="503"):
        client.login(USERNAME, CALLER_VALUE)
    assert calls["count"] == 1
    client.close()
    http_client.close()


def test_closed_client_rejects_list_and_token_check() -> None:
    client, http_client, _store = _client(lambda _request: httpx.Response(200, json=_page()))
    client.close()
    with pytest.raises(TransportError, match="closed"):
        client.list_activities()
    with pytest.raises(TransportError, match="closed"):
        client.has_access_token()
    http_client.close()


@pytest.mark.parametrize(
    "payload",
    [
        ["nope"],
        {"error": False, "code": 200, "data": []},
        {"error": False, "code": 200, "data": {"results": ["nope"]}},
        {"error": False, "code": 200, "data": {"results": [], "currentPage": True}},
    ],
)
def test_malformed_activities_payload_raises_response_error(payload: object) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError):
        client.list_activities()
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "payload",
    [
        {"error": False, "code": 500, "data": {"results": []}},
        {"error": True, "data": {"results": []}},
    ],
)
def test_refused_activities_payload_raises_request_refused_error(payload: object) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    client, http_client, _store = _client(handler)
    with pytest.raises(RequestRefusedError):
        client.list_activities()
    client.close()
    http_client.close()


def test_http_401_then_body_401_reauths_only_once() -> None:
    calls = {"login": 0, "list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["list"] += 1
        if calls["list"] == 1:
            return httpx.Response(401)
        return httpx.Response(200, json=_page(code=401))

    client, http_client, store = _client(
        handler, username=USERNAME, password=CALLER_VALUE, token=None
    )
    store.save(Session(device_id=DEVICE_ID))
    client.login(USERNAME, CALLER_VALUE)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client.list_activities()
    assert calls == {"login": 2, "list": 2}
    client.close()
    http_client.close()


def test_reauth_busy_login_raises_session_busy_error() -> None:
    calls = {"login": 0, "list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            if calls["login"] == 1:
                return httpx.Response(200, json=_login_body())
            return httpx.Response(200, json={"Success": False, "LoginType": 4})
        calls["list"] += 1
        return httpx.Response(401)

    client, http_client, store = _client(
        handler, username=USERNAME, password=CALLER_VALUE, token=None
    )
    store.save(Session(device_id=DEVICE_ID))
    client.login(USERNAME, CALLER_VALUE)
    with pytest.raises(SessionBusyError, match="open session"):
        client.list_activities()
    assert calls == {"login": 2, "list": 1}
    client.close()
    http_client.close()


def test_body_401_after_reauth_still_rejects_the_token() -> None:
    calls = {"login": 0, "list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["list"] += 1
        return httpx.Response(200, json=_page(code=401))

    client, http_client, store = _client(
        handler, username=USERNAME, password=CALLER_VALUE, token=None
    )
    store.save(Session(device_id=DEVICE_ID))
    client.login(USERNAME, CALLER_VALUE)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client.list_activities()
    assert calls == {"login": 2, "list": 2}
    client.close()
    http_client.close()


def test_list_activities_rejects_non_string_sport_type() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_page([_record(sportType=1)]))

    client, http_client, _store = _client(handler)
    activity = client.list_activities().activities[0]
    assert activity.sport_type is None
    assert activity.type == "ride"
    client.close()
    http_client.close()


def test_activity_keeps_sport_type_enum() -> None:
    activity = Activity(id=ACTIVITY_ID, sport_type=SportType.CYCLING)
    assert activity.sport_type is SportType.CYCLING


def test_activity_json_roundtrip_keeps_sport_type() -> None:
    activity = Activity(id=ACTIVITY_ID, type="ride", sport_type=SportType.CYCLING)
    assert Activity.model_validate_json(activity.model_dump_json()) == activity


def test_list_activities_treats_empty_sport_type_as_missing() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_page([_record(sportType="")]))

    client, http_client, _store = _client(handler)
    activity = client.list_activities().activities[0]
    assert activity.sport_type is None
    client.close()
    http_client.close()


def test_list_activities_maps_unknown_sport_name() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_page([_record(sportType="running")]))

    client, http_client, _store = _client(handler)
    activity = client.list_activities().activities[0]
    assert activity.sport_type is SportType.UNKNOWN
    assert activity.type == "ride"
    client.close()
    http_client.close()


def test_activity_metrics_keep_zero_except_heart_rate() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_page([_record(watt=0, heartrate=0, elevation=0)]),
        )

    client, http_client, _store = _client(handler)
    activity = client.list_activities().activities[0]
    assert activity.average_power_watts == 0.0
    assert activity.average_heart_rate_bpm is None
    assert activity.elevation_m == 0.0
    client.close()
    http_client.close()


def test_activity_metrics_are_read() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_page([_record(watt=180, heartrate=142, elevation=35.5)]),
        )

    client, http_client, _store = _client(handler)
    activity = client.list_activities().activities[0]
    assert activity.average_power_watts == 180.0
    assert activity.average_heart_rate_bpm == 142.0
    assert activity.elevation_m == 35.5
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("watt", True),
        ("watt", "180"),
        ("watt", -1),
        ("heartrate", True),
        ("heartrate", "142"),
        ("heartrate", -1),
        ("elevation", True),
        ("elevation", "10"),
        ("elevation", -1),
    ],
)
def test_invalid_activity_metric_becomes_none(
    field: str, value: object, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_page([_record(**{field: value})]))

    client, http_client, _store = _client(handler)
    with caplog.at_level(logging.WARNING, logger="mywhoosh_api_client"):
        activity = client.list_activities().activities[0]
    public = {
        "watt": "average_power_watts",
        "heartrate": "average_heart_rate_bpm",
        "elevation": "elevation_m",
    }[field]
    assert getattr(activity, public) is None
    assert public in caplog.text
    assert "180" not in caplog.text
    assert "142" not in caplog.text
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    ("field", "token", "public"),
    [
        ("watt", "NaN", "average_power_watts"),
        ("watt", "Infinity", "average_power_watts"),
        ("heartrate", "-Infinity", "average_heart_rate_bpm"),
        ("elevation", "NaN", "elevation_m"),
    ],
)
def test_non_finite_activity_metric_becomes_none_without_values(
    field: str, token: str, public: str, caplog: pytest.LogCaptureFixture
) -> None:
    body = (
        '{"error":false,"code":200,"data":{"results":[{"id":"'
        + ACTIVITY_ID
        + '","title":"'
        + TITLE
        + '","'
        + field
        + '":'
        + token
        + "}]}}"
    )

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body.encode())

    client, http_client, _store = _client(handler)
    with caplog.at_level(logging.WARNING, logger="mywhoosh_api_client"):
        activity = client.list_activities().activities[0]
    assert getattr(activity, public) is None
    assert public in caplog.text
    assert token not in caplog.text
    assert TITLE not in caplog.text
    client.close()
    http_client.close()


def test_user_activity_still_rejects_invalid_optional_fields() -> None:
    with pytest.raises(ValueError, match="metric"):
        Activity.model_validate({"id": ACTIVITY_ID, "distance": "12.5"})
    with pytest.raises(ValueError, match="metric"):
        Activity.model_validate({"id": ACTIVITY_ID, "distance": -1})
    with pytest.raises(ValueError, match="metric"):
        Activity.model_validate({"id": ACTIVITY_ID, "watt": -1})
    with pytest.raises(ValueError, match="metric"):
        Activity.model_validate({"id": ACTIVITY_ID, "heartrate": True})
    with pytest.raises(ValueError, match="metric"):
        Activity.model_validate({"id": ACTIVITY_ID, "elevation": "10"})


@pytest.mark.parametrize(
    "field_name",
    [name for name in Activity.model_fields if name != "id"],
)
def test_invalid_optional_field_from_model_becomes_none(
    field_name: str, caplog: pytest.LogCaptureFixture
) -> None:
    alias = Activity.model_fields[field_name].alias
    server_key = field_name if alias is None else alias

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_page([_record(**{server_key: {}})]))

    client, http_client, _store = _client(handler)
    with caplog.at_level(logging.WARNING, logger="mywhoosh_api_client"):
        activity = client.list_activities().activities[0]
    assert activity.id == ACTIVITY_ID
    assert getattr(activity, field_name) is None
    assert field_name in caplog.text
    client.close()
    http_client.close()


def test_invalid_optional_fields_log_once_per_page(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_page(
                [
                    _record(id="one", distance="bad"),
                    _record(id="two", distance="worse"),
                ]
            ),
        )

    client, http_client, _store = _client(handler)
    with caplog.at_level(logging.WARNING, logger="mywhoosh_api_client"):
        activities = client.list_activities().activities
    assert [activity.distance_km for activity in activities] == [None, None]
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "distance_km" in warnings[0].getMessage()
    assert "2" in warnings[0].getMessage()
    assert "bad" not in caplog.text
    assert "worse" not in caplog.text
    client.close()
    http_client.close()


def test_login_uses_the_login_host() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["host"] = request.url.host
        return httpx.Response(200, json=_login_body())

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(http_client=http_client)
    client.login(USERNAME, CALLER_VALUE)
    assert seen["host"] == "services.mywhoosh.com"
    client.close()
    http_client.close()
