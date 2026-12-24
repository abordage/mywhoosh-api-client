import logging
import traceback
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from mywhoosh_api_client import (
    APIError,
    AuthenticationError,
    CalendarEntry,
    CalendarEntryState,
    CalendarEntryType,
    Client,
    RequestRefusedError,
    ResponseError,
    Session,
    SportType,
    TransportError,
)
from mywhoosh_api_client._calendar import CALENDAR_PATH
from mywhoosh_api_client._login import LOGIN_PATH
from mywhoosh_api_client._session import MemorySessionStore

USERNAME = "rider@example.test"
CALLER_VALUE = "secret-password"
ACCESS = "secret-token"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"
ENTRY_ID = "calendar-secret-id"
WORKOUT_ID = "workout-secret-id"
TITLE = "Secret workout title"
DESCRIPTION = "Secret workout description"
START = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
END = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
START_EPOCH = int(START.timestamp())
END_EPOCH = int(START.timestamp()) + 3600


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
        "TaskId": ENTRY_ID,
        "TaskType": "E_Simple_Workout",
        "TaskTypeId": WORKOUT_ID,
        "TaskName": TITLE,
        "TaskDescription": DESCRIPTION,
        "TaskStartedTimeEpoc": START_EPOCH,
        "TaskEndEpochTime": END_EPOCH,
        "TaskState": "E_NotStarted",
        "TSS": 42,
        "SportMode": "E_Cycling",
    }
    payload.update(overrides)
    return payload


def _body(
    records: list[object] | None = None,
    *,
    status: bool = True,
    code: int = 200,
) -> dict[str, object]:
    return {
        "code": code,
        "status": status,
        "errors": [],
        "data": {
            "startDate": START_EPOCH,
            "endDate": int(END.timestamp()),
            "taskList": [_record()] if records is None else records,
        },
    }


def _login_body() -> dict[str, object]:
    return {
        "Success": True,
        "AccessToken": ACCESS,
        "WhooshId": "00000000-0000-0000-0000-000000000001",
    }


def _query(request: httpx.Request) -> dict[str, list[str]]:
    return parse_qs(urlparse(str(request.url)).query)


def test_list_calendar_reads_entries_in_start_order() -> None:
    later = _record(
        TaskId="later-id",
        TaskStartedTimeEpoc=START_EPOCH + 100,
        TaskName="Later",
    )
    earlier = _record(TaskId="earlier-id", TaskStartedTimeEpoc=START_EPOCH)
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["host"] = request.url.host
        seen["path"] = request.url.path
        seen["method"] = request.method
        seen["authorization"] = request.headers.get("Authorization")
        seen["query"] = _query(request)
        return httpx.Response(200, json=_body([later, earlier]))

    client, http_client, _store = _client(handler)
    entries = client.list_calendar(START, END)
    assert [entry.id for entry in entries] == ["earlier-id", "later-id"]
    entry = entries[0]
    assert isinstance(entry, CalendarEntry)
    assert entry.type is CalendarEntryType.WORKOUT
    assert entry.state is CalendarEntryState.NOT_STARTED
    assert entry.workout_id == WORKOUT_ID
    assert entry.title == TITLE
    assert entry.description == DESCRIPTION
    assert entry.starts_at == START
    assert entry.ends_at == datetime.fromtimestamp(END_EPOCH, UTC)
    assert entry.tss == 42.0
    assert entry.sport_type is SportType.CYCLING
    assert seen["host"] == "service14.mywhoosh.com"
    assert seen["path"] == CALENDAR_PATH
    assert seen["method"] == "GET"
    assert seen["authorization"] == f"Bearer {ACCESS}"
    assert seen["query"] == {
        "startDate": [str(int(START.timestamp()))],
        "endDate": [str(int(END.timestamp()))],
    }
    client.close()
    http_client.close()


def test_list_calendar_maps_types_states_and_empty_text() -> None:
    records: list[object] = [
        _record(
            TaskId="free-id",
            TaskType="E_FreeRide",
            TaskTypeId=WORKOUT_ID,
            TaskName="",
            TaskDescription="",
            TaskState="E_Completed",
            TSS=0,
        ),
        _record(
            TaskId="event-id",
            TaskType="E_Event",
            TaskTypeId="event-secret",
            TaskState="E_UnknownState",
            TaskStartedTimeEpoc=START_EPOCH + 10,
        ),
        _record(
            TaskId="other-id",
            TaskType="E_Other",
            TaskStartedTimeEpoc=START_EPOCH + 20,
        ),
    ]

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_body(records))

    client, http_client, _store = _client(handler)
    entries = client.list_calendar(START, END)
    free_ride, event, other = entries
    assert free_ride.type is CalendarEntryType.FREE_RIDE
    assert free_ride.state is CalendarEntryState.COMPLETED
    assert free_ride.workout_id is None
    assert free_ride.title is None
    assert free_ride.description is None
    assert free_ride.tss == 0.0
    assert event.type is CalendarEntryType.EVENT
    assert event.state is CalendarEntryState.UNKNOWN
    assert event.workout_id is None
    assert other.type is CalendarEntryType.UNKNOWN
    client.close()
    http_client.close()


def test_list_calendar_accepts_empty_list() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_body([]))

    client, http_client, _store = _client(handler)
    assert client.list_calendar(START, END) == ()
    client.close()
    http_client.close()


def test_list_calendar_rounds_fractional_seconds_up() -> None:
    seen: dict[str, list[str]] = {}
    start = datetime(2026, 12, 22, 10, 0, 0, 500000, tzinfo=UTC)
    end = datetime(2026, 12, 22, 11, 0, 0, 100000, tzinfo=UTC)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(_query(request))
        return httpx.Response(200, json=_body([]))

    client, http_client, _store = _client(handler)
    client.list_calendar(start, end)
    assert seen["startDate"] == [str(int(start.timestamp()) + 1)]
    assert seen["endDate"] == [str(int(end.timestamp()) + 1)]
    client.close()
    http_client.close()


def test_list_calendar_accepts_the_same_instant_in_other_zones() -> None:
    seen: dict[str, list[str]] = {}
    plus_three = timezone(timedelta(hours=3))
    start = datetime(2026, 12, 22, 13, 0, tzinfo=plus_three)
    end = datetime(2026, 12, 23, 13, 0, tzinfo=plus_three)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(_query(request))
        return httpx.Response(200, json=_body([]))

    client, http_client, _store = _client(handler)
    client.list_calendar(start, end)
    assert seen["startDate"] == [str(int(START.timestamp()))]
    assert seen["endDate"] == [str(int(END.timestamp()))]
    client.close()
    http_client.close()


@pytest.mark.parametrize("argument", ["start", "end"])
def test_list_calendar_rejects_naive_datetime(argument: str) -> None:
    client, http_client, _store = _client(lambda _request: httpx.Response(500))
    start = START if argument == "end" else datetime(2026, 12, 22, 10, 0)  # noqa: DTZ001
    end = END if argument == "start" else datetime(2026, 12, 23, 10, 0)  # noqa: DTZ001
    with pytest.raises(ValueError, match=argument):
        client.list_calendar(start, end)
    client.close()
    http_client.close()


def test_list_calendar_rejects_end_not_after_start() -> None:
    client, http_client, _store = _client(lambda _request: httpx.Response(500))
    with pytest.raises(ValueError, match="end"):
        client.list_calendar(START, START)
    with pytest.raises(ValueError, match="end"):
        client.list_calendar(END, START)
    client.close()
    http_client.close()


class _BerlinFold(tzinfo):
    def utcoffset(self, dt: datetime | None) -> timedelta | None:
        if dt is None:
            return None
        return timedelta(hours=1 if dt.fold else 2)

    def dst(self, dt: datetime | None) -> timedelta | None:
        if dt is None:
            return None
        return timedelta(hours=0 if dt.fold else 1)

    def tzname(self, dt: datetime | None) -> str | None:
        if dt is None:
            return None
        return "CET" if dt.fold else "CEST"


def test_list_calendar_compares_period_bounds_as_instants() -> None:
    berlin = _BerlinFold()
    start = datetime(2026, 10, 25, 2, 45, tzinfo=berlin)
    end = datetime(2026, 10, 25, 2, 15, tzinfo=berlin, fold=1)
    seen: dict[str, list[str]] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(_query(request))
        return httpx.Response(200, json=_body([]))

    client, http_client, _store = _client(handler)
    assert client.list_calendar(start, end) == ()
    assert seen["startDate"] == [str(int(start.timestamp()))]
    assert seen["endDate"] == [str(int(end.timestamp()))]
    with pytest.raises(ValueError, match="end"):
        client.list_calendar(end, start)
    client.close()
    http_client.close()


def test_repr_omits_private_calendar_fields() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_body())

    client, http_client, _store = _client(handler)
    entry = client.list_calendar(START, END)[0]
    text = repr(entry)
    assert text == f"CalendarEntry(id={ENTRY_ID!r})"
    assert str(entry) == f"id={ENTRY_ID!r}"
    for secret in (WORKOUT_ID, TITLE, DESCRIPTION, START.isoformat()):
        assert secret not in text
    client.close()
    http_client.close()


def test_calendar_logs_and_errors_omit_private_fields(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_body([_record(TaskStartedTimeEpoc="bad")]))

    client, http_client, _store = _client(handler)
    with (
        caplog.at_level(logging.DEBUG, logger="mywhoosh_api_client"),
        pytest.raises(ResponseError, match=r"data\.taskList\.0\.starts_at") as caught,
    ):
        client.list_calendar(START, END)
    text = caplog.text + str(caught.value) + "".join(traceback.format_exception(caught.value))
    for secret in (ENTRY_ID, WORKOUT_ID, TITLE, DESCRIPTION, ACCESS, "bad"):
        assert secret not in text
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "overrides",
    [
        {"TaskStartedTimeEpoc": True},
        {"TaskStartedTimeEpoc": "1700000000"},
        {"TaskStartedTimeEpoc": -1},
        {"TaskStartedTimeEpoc": 10**20},
        {"TaskEndEpochTime": True},
        {"TaskEndEpochTime": "1"},
        {"TaskEndEpochTime": -5},
        {"TSS": True},
        {"TSS": "42"},
        {"TSS": -1},
        {"TaskId": ""},
        {"TaskTypeId": 12},
        {"TaskName": ["Secret workout title"]},
        {"TaskDescription": 1},
        {"SportMode": 1},
    ],
)
def test_invalid_calendar_fields_raise_response_error(overrides: dict[str, object]) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_body([_record(**overrides)]))

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError):
        client.list_calendar(START, END)
    client.close()
    http_client.close()


def test_zero_end_epoch_becomes_none() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_body([_record(TaskEndEpochTime=0)]))

    client, http_client, _store = _client(handler)
    entry = client.list_calendar(START, END)[0]
    assert entry.ends_at is None
    client.close()
    http_client.close()


def test_http_401_without_reauth_rejects_the_token() -> None:
    calls = {"login": 0, "list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["list"] += 1
        return httpx.Response(401)

    client, http_client, _store = _client(handler)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client.list_calendar(START, END)
    assert calls == {"login": 0, "list": 1}
    client.close()
    http_client.close()


def test_body_401_is_treated_as_rejected_token() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_body(code=401, status=False))

    client, http_client, _store = _client(handler)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client.list_calendar(START, END)
    client.close()
    http_client.close()


def test_http_401_with_reauth_logs_in_once_more() -> None:
    calls = {"login": 0, "list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["list"] += 1
        if calls["list"] == 1:
            return httpx.Response(401)
        return httpx.Response(200, json=_body())

    client, http_client, store = _client(
        handler, username=USERNAME, password=CALLER_VALUE, token=None
    )
    store.save(Session(device_id=DEVICE_ID))
    client.login(USERNAME, CALLER_VALUE)
    entries = client.list_calendar(START, END)
    assert len(entries) == 1
    assert calls == {"login": 2, "list": 2}
    client.close()
    http_client.close()


def test_list_calendar_missing_body_404_is_api_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"status": False, "code": 404})

    client, http_client, _store = _client(handler)
    with pytest.raises(APIError) as caught:
        client.list_calendar(START, END)
    assert caught.value.status_code == 404
    client.close()
    http_client.close()


def test_list_calendar_retries_503_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    calls = {"count": 0}
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", sleeps.append)

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(503)
        return httpx.Response(200, json=_body())

    client, http_client, _store = _client(handler)
    entries = client.list_calendar(START, END)
    assert len(entries) == 1
    assert calls["count"] == 2
    assert sleeps == [0.5]
    client.close()
    http_client.close()


def test_missing_token_rejects_list_calendar() -> None:
    client, http_client, _store = _client(lambda _request: httpx.Response(500), token=None)
    with pytest.raises(AuthenticationError, match="token is missing"):
        client.list_calendar(START, END)
    client.close()
    http_client.close()


def test_closed_client_rejects_list_calendar() -> None:
    client, http_client, _store = _client(lambda _request: httpx.Response(200, json=_body()))
    client.close()
    with pytest.raises(TransportError, match="closed"):
        client.list_calendar(START, END)
    http_client.close()


@pytest.mark.parametrize(
    "payload",
    [
        ["nope"],
        {"code": 200, "data": []},
        {"code": 200, "data": {"taskList": ["nope"]}},
    ],
)
def test_malformed_calendar_payload_raises_response_error(payload: object) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError):
        client.list_calendar(START, END)
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "payload",
    [
        {"code": 500, "data": {"taskList": []}},
        {"code": 200, "status": False, "data": {"taskList": []}},
        {"status": False},
    ],
)
def test_refused_calendar_payload_raises_request_refused_error(payload: object) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    client, http_client, _store = _client(handler)
    with pytest.raises(RequestRefusedError):
        client.list_calendar(START, END)
    client.close()
    http_client.close()


def test_calendar_json_roundtrip_keeps_sport_type() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_body())

    client, http_client, _store = _client(handler)
    entry = client.list_calendar(START, END)[0]
    assert CalendarEntry.model_validate_json(entry.model_dump_json()) == entry
    client.close()
    http_client.close()


def test_list_calendar_treats_empty_sport_mode_as_missing() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_body([_record(SportMode="")]))

    client, http_client, _store = _client(handler)
    entry = client.list_calendar(START, END)[0]
    assert entry.sport_type is None
    client.close()
    http_client.close()


def test_list_calendar_maps_unknown_sport_name() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_body([_record(SportMode="E_Running")]))

    client, http_client, _store = _client(handler)
    entry = client.list_calendar(START, END)[0]
    assert entry.sport_type is SportType.UNKNOWN
    client.close()
    http_client.close()


def test_http_500_raises_api_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    client, http_client, _store = _client(handler)
    with pytest.raises(APIError, match="500"):
        client.list_calendar(START, END)
    client.close()
    http_client.close()
