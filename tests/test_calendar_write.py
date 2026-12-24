import json
import logging
import traceback
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from urllib.parse import unquote

import httpx
import pytest

from mywhoosh_api_client import (
    APIError,
    AuthenticationError,
    CalendarEntry,
    CalendarEntryState,
    CalendarEntryType,
    Client,
    CustomWorkout,
    RequestRefusedError,
    ResponseError,
    Session,
    SportType,
    TransportError,
    Workout,
    WriteOutcomeUnknownError,
)
from mywhoosh_api_client._calendar import CALENDAR_CREATE_PATH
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
DURATION = timedelta(hours=1)
START_EPOCH = int(START.timestamp())
END_EPOCH = START_EPOCH + 3600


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


def _create_body() -> dict[str, object]:
    return {
        "TaskId": "",
        "CurDayId": "",
        "TaskType": "E_Simple_Workout",
        "TaskTypeId": WORKOUT_ID,
        "TaskName": TITLE,
        "TaskDescription": DESCRIPTION,
        "TaskState": "E_NotStarted",
        "TaskStartedTimeEpoc": START_EPOCH,
        "TaskEndEpochTime": END_EPOCH,
        "DayNo": 0,
        "MapId": 0,
        "TSS": 42,
        "SportMode": "E_Cycling",
        "TotalKilometers": 0,
        "TotalElevation": 0,
    }


def _ok(data: object) -> dict[str, object]:
    return {"status": True, "code": 200, "data": data, "message": "ok", "errors": []}


def _workout(**overrides: object) -> Workout:
    payload: dict[str, object] = {
        "id": WORKOUT_ID,
        "title": TITLE,
        "description": DESCRIPTION,
        "duration": DURATION,
        "tss": 42,
        "category": "Endurance",
    }
    payload.update(overrides)
    return Workout.model_validate(payload)


def _custom(**overrides: object) -> CustomWorkout:
    payload: dict[str, object] = {
        "id": WORKOUT_ID,
        "title": TITLE,
        "description": DESCRIPTION,
        "duration": DURATION,
        "tss": 42,
    }
    payload.update(overrides)
    return CustomWorkout.model_validate(payload)


def _entry(**overrides: object) -> CalendarEntry:
    payload: dict[str, object] = {
        "id": ENTRY_ID,
        "type": CalendarEntryType.WORKOUT,
        "state": CalendarEntryState.NOT_STARTED,
        "workout_id": WORKOUT_ID,
        "title": TITLE,
        "description": DESCRIPTION,
        "starts_at": START,
        "ends_at": START + DURATION,
        "tss": 42,
        "sport_type": SportType.CYCLING,
    }
    payload.update(overrides)
    return CalendarEntry.model_validate(payload)


def _schedule(client: Client) -> CalendarEntry:
    return client.schedule_workout(_workout(), START)


def test_schedule_workout_sends_the_full_body_and_returns_the_entry() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == CALENDAR_CREATE_PATH
        seen["body"] = json.loads(request.content)
        seen["text"] = request.content.decode()
        return httpx.Response(200, json=_ok(_record()))

    client, http_client, _store = _client(handler)
    entry = _schedule(client)
    assert seen["body"] == _create_body()
    assert '"TSS":42' in str(seen["text"]).replace(" ", "")
    assert '"TSS":42.0' not in str(seen["text"]).replace(" ", "")
    assert entry.id == ENTRY_ID
    assert entry.workout_id == WORKOUT_ID
    assert entry.title == TITLE
    client.close()
    http_client.close()


def test_schedule_workout_rounds_fractional_start_and_duration_up() -> None:
    seen: dict[str, object] = {}
    start = datetime(2026, 12, 22, 10, 0, 0, 1, tzinfo=UTC)

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        body = seen["body"]
        assert isinstance(body, dict)
        return httpx.Response(
            200,
            json=_ok(
                _record(
                    TaskStartedTimeEpoc=body["TaskStartedTimeEpoc"],
                    TaskEndEpochTime=body["TaskEndEpochTime"],
                )
            ),
        )

    client, http_client, _store = _client(handler)
    client.schedule_workout(
        _workout(duration=timedelta(seconds=1, microseconds=1), tss=None, description=None),
        start,
    )
    body = seen["body"]
    assert isinstance(body, dict)
    assert body["TaskStartedTimeEpoc"] == START_EPOCH + 1
    assert body["TaskEndEpochTime"] == START_EPOCH + 3
    assert body["TaskDescription"] == ""
    assert body["TSS"] == 0
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    ("workout", "start", "match"),
    [
        ("42", START, "Workout, CustomWorkout or CalendarEntry"),
        (_workout(duration=timedelta(0)), START, "duration"),
        (_workout(tss=-1), START, "tss"),
        (_workout(), datetime(2026, 12, 22, 10, 0), "start"),  # noqa: DTZ001
        (_custom(duration=timedelta(0)), START, "duration"),
        (_entry(type=CalendarEntryType.FREE_RIDE, workout_id=None), START, "calendar workout"),
        (_entry(workout_id=None), START, "workout_id"),
        (_entry(title=None), START, "title"),
        (_entry(ends_at=None), START, "ends_at"),
        (_entry(sport_type=SportType.UNKNOWN), START, "sport_type"),
        (_entry(ends_at=START), START, "duration"),
    ],
)
def test_schedule_workout_rejects_invalid_arguments(
    workout: object, start: datetime, match: str
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler)
    with pytest.raises(ValueError, match=match):
        client.schedule_workout(workout, start)  # type: ignore[arg-type]
    client.close()
    http_client.close()


def test_schedule_workout_accepts_custom_workout_and_calendar_entry() -> None:
    bodies: list[object] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=_ok(_record()))

    client, http_client, _store = _client(handler)
    client.schedule_workout(_custom(tss=None), START)
    client.schedule_workout(_entry(tss=None, sport_type=None), START)
    assert bodies[0] == {**_create_body(), "TSS": 0}
    assert bodies[1] == {**_create_body(), "TSS": 0}
    client.close()
    http_client.close()


def test_schedule_workout_does_not_retry_timeout() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        raise httpx.TimeoutException("timeout")

    client, http_client, _store = _client(handler)
    with pytest.raises(WriteOutcomeUnknownError, match="schedule_workout"):
        _schedule(client)
    assert calls["count"] == 1
    client.close()
    http_client.close()


def test_schedule_workout_does_not_retry_server_error() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(503)

    client, http_client, _store = _client(handler)
    with pytest.raises(WriteOutcomeUnknownError, match="schedule_workout") as caught:
        _schedule(client)
    assert isinstance(caught.value.__cause__, APIError)
    assert caught.value.__cause__.status_code == 503
    assert calls["count"] == 1
    client.close()
    http_client.close()


def test_schedule_workout_retries_once_after_rejected_token() -> None:
    calls = {"create": 0, "login": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(
                200,
                json={
                    "Success": True,
                    "AccessToken": "fresh-token",
                    "WhooshId": "whoosh-1",
                },
            )
        calls["create"] += 1
        if calls["create"] == 1:
            return httpx.Response(401)
        return httpx.Response(200, json=_ok(_record()))

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client, session_store=store, username=USERNAME, password=CALLER_VALUE
    )
    client.login(USERNAME, CALLER_VALUE)
    entry = _schedule(client)
    assert entry.id == ENTRY_ID
    assert calls["create"] == 2
    client.close()
    http_client.close()


def test_schedule_workout_status_false_is_write_outcome_unknown() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": False, "code": 200, "data": _record()})

    client, http_client, _store = _client(handler)
    with pytest.raises(WriteOutcomeUnknownError, match="schedule_workout") as caught:
        _schedule(client)
    assert isinstance(caught.value.__cause__, RequestRefusedError)
    client.close()
    http_client.close()


def test_schedule_workout_unparsed_success_says_entry_may_exist() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_ok({"TaskId": ""}))

    client, http_client, _store = _client(handler)
    with pytest.raises(WriteOutcomeUnknownError, match="schedule_workout") as caught:
        _schedule(client)
    assert isinstance(caught.value.__cause__, ResponseError)
    client.close()
    http_client.close()


def test_delete_calendar_entry_quotes_id_and_accepts_success() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["method"] = request.method
        return httpx.Response(200, json=_ok({"id": ENTRY_ID}))

    client, http_client, _store = _client(handler)
    client.delete_calendar_entry(ENTRY_ID)
    assert seen["method"] == "DELETE"
    assert unquote(seen["path"].rsplit("/", 1)[-1]) == ENTRY_ID
    client.close()
    http_client.close()


@pytest.mark.parametrize("entry_id", ["", ".", "..", "a/b", "a?b", "a#b", "a%b", "a b", "a\nb"])
def test_delete_calendar_entry_rejects_unsafe_id(entry_id: str) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler)
    with pytest.raises(ValueError, match="entry id is not a safe calendar identifier"):
        client.delete_calendar_entry(entry_id)
    client.close()
    http_client.close()


def test_delete_calendar_entry_missing_is_success() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404,
            json={"status": False, "code": 404, "message": "gone"},
        )

    client, http_client, _store = _client(handler)
    client.delete_calendar_entry(ENTRY_ID)
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404, json={"status": True, "code": 404}),
        httpx.Response(404, json={"status": False, "code": 400}),
        httpx.Response(404, json={"status": False}),
        httpx.Response(404, json={"code": 404}),
        httpx.Response(404, json={"status": False, "code": "404"}),
        httpx.Response(404, json={"status": False, "code": 404.0}),
        httpx.Response(404, json={"status": 0, "code": 404}),
        httpx.Response(404, json=[{"status": False, "code": 404}]),
        httpx.Response(404, content=b"not-json"),
        httpx.Response(404),
    ],
)
def test_delete_calendar_entry_other_404_is_api_error(response: httpx.Response) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return response

    client, http_client, _store = _client(handler)
    with pytest.raises(APIError) as caught:
        client.delete_calendar_entry(ENTRY_ID)
    assert caught.value.status_code == 404
    assert "gone" not in str(caught.value)
    assert "not-json" not in str(caught.value)
    client.close()
    http_client.close()


def test_schedule_workout_missing_body_404_is_api_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"status": False, "code": 404})

    client, http_client, _store = _client(handler)
    with pytest.raises(APIError) as caught:
        _schedule(client)
    assert caught.value.status_code == 404
    client.close()
    http_client.close()


def test_delete_calendar_entry_does_not_retry_timeout() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        raise httpx.TimeoutException("timeout")

    client, http_client, _store = _client(handler)
    with pytest.raises(WriteOutcomeUnknownError, match="delete_calendar_entry"):
        client.delete_calendar_entry(ENTRY_ID)
    assert calls["count"] == 1
    client.close()
    http_client.close()


def test_closed_client_rejects_calendar_writes() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler)
    client.close()
    with pytest.raises(TransportError, match="closed"):
        _schedule(client)
    with pytest.raises(TransportError, match="closed"):
        client.delete_calendar_entry(ENTRY_ID)
    http_client.close()


def test_calendar_write_logs_and_errors_omit_private_fields(
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls = {"delete": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json=_ok({"TaskId": ""}))
        calls["delete"] += 1
        if calls["delete"] == 1:
            return httpx.Response(
                404,
                content=b'{"status":false,"code":404,"note":"secret-body"}',
            )
        return httpx.Response(404, content=b"secret-body")

    client, http_client, _store = _client(handler)
    library_log = logging.getLogger("mywhoosh_api_client")
    with caplog.at_level(logging.DEBUG, logger="mywhoosh_api_client"):
        with pytest.raises(WriteOutcomeUnknownError) as created:
            _schedule(client)
        client.delete_calendar_entry(ENTRY_ID)
        with pytest.raises(APIError) as missing:
            client.delete_calendar_entry(ENTRY_ID)
    text = "".join(traceback.format_exception(created.value))
    missing_text = "".join(traceback.format_exception(missing.value))
    logged = "\n".join(
        record.getMessage() for record in caplog.records if record.name.startswith(library_log.name)
    )
    for secret in (ENTRY_ID, WORKOUT_ID, TITLE, DESCRIPTION, ACCESS, "secret-body"):
        assert secret not in str(created.value)
        assert secret not in text
        assert secret not in logged
    assert ENTRY_ID not in str(missing.value)
    assert ENTRY_ID not in missing_text
    assert ENTRY_ID not in logged
    assert "secret-body" not in str(missing.value)
    assert "secret-body" not in missing_text
    assert "/v1/task/{id}" in logged
    client.close()
    http_client.close()


def test_schedule_workout_without_token_is_authentication_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler, token=None)
    with pytest.raises(AuthenticationError):
        _schedule(client)
    client.close()
    http_client.close()


def test_schedule_workout_keeps_title_spaces() -> None:
    seen: dict[str, object] = {}
    title = " Secret title "

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_ok(_record(TaskName=title)))

    client, http_client, _store = _client(handler)
    client.schedule_workout(_workout(title=title, tss=None, description=None), START)
    body = seen["body"]
    assert isinstance(body, dict)
    assert body["TaskName"] == title
    client.close()
    http_client.close()


def test_calendar_writes_do_not_retry_rate_limit() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(429)

    client, http_client, _store = _client(handler)
    with pytest.raises(APIError) as scheduled:
        _schedule(client)
    assert scheduled.value.status_code == 429
    with pytest.raises(APIError) as deleted:
        client.delete_calendar_entry(ENTRY_ID)
    assert deleted.value.status_code == 429
    assert calls["count"] == 2
    client.close()
    http_client.close()


def test_delete_calendar_entry_retries_once_after_rejected_token() -> None:
    calls = {"delete": 0, "login": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(
                200,
                json={
                    "Success": True,
                    "AccessToken": "fresh-token",
                    "WhooshId": "whoosh-1",
                },
            )
        calls["delete"] += 1
        if calls["delete"] == 1:
            return httpx.Response(401)
        return httpx.Response(200, json=_ok({"id": ENTRY_ID}))

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client, session_store=store, username=USERNAME, password=CALLER_VALUE
    )
    client.login(USERNAME, CALLER_VALUE)
    client.delete_calendar_entry(ENTRY_ID)
    assert calls["delete"] == 2
    client.close()
    http_client.close()


def test_schedule_workout_keeps_other_timezone_start() -> None:
    seen: dict[str, object] = {}
    plus_three = timezone(timedelta(hours=3))
    start = datetime(2026, 12, 22, 13, 0, tzinfo=plus_three)

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_ok(_record()))

    client, http_client, _store = _client(handler)
    client.schedule_workout(_workout(), start)
    body = seen["body"]
    assert isinstance(body, dict)
    assert body["TaskStartedTimeEpoc"] == START_EPOCH
    client.close()
    http_client.close()


def test_delete_calendar_entry_accepts_calendar_entry() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        return httpx.Response(200, json=_ok({"id": ENTRY_ID}))

    client, http_client, _store = _client(handler)
    client.delete_calendar_entry(_entry())
    assert unquote(seen["path"].rsplit("/", 1)[-1]) == ENTRY_ID
    client.close()
    http_client.close()


def test_delete_calendar_entry_rejects_other_types_without_values() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler)
    with pytest.raises(ValueError, match="CalendarEntry or an id") as caught:
        client.delete_calendar_entry(_workout())  # type: ignore[arg-type]
    assert ENTRY_ID not in str(caught.value)
    assert TITLE not in str(caught.value)
    client.close()
    http_client.close()
