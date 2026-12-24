import io
import json
import logging
import re
import traceback
import zipfile
from collections.abc import Callable
from datetime import timedelta

import httpx
import pytest

from mywhoosh_api_client import (
    APIError,
    Client,
    ResponseError,
    Session,
    WorkoutMessage,
    WorkoutNotFoundError,
    WorkoutStep,
    WorkoutStepType,
    WriteOutcomeUnknownError,
)
from mywhoosh_api_client._custom import CUSTOM_PATH, parse_custom_archive
from mywhoosh_api_client._custom_write import (
    CUSTOM_WRITE_PATH,
    apply_custom_update,
    build_custom_workout,
    custom_write_body,
    next_custom_workout_id,
)
from mywhoosh_api_client._login import LOGIN_PATH
from mywhoosh_api_client._session import MemorySessionStore

USERNAME = "rider@example.test"
CALLER_VALUE = "secret-password"
ACCESS = "secret-token"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"
WHOOSH_ID = "whoosh-secret-id"
WORKOUT_ID = "42"
TITLE = "Secret custom title"
NEW_TITLE = "Secret updated title"
DESCRIPTION = "Secret custom description"
MESSAGE = "Secret custom message"
ZIP_URL = "https://cdn.example.test/custom-secret.zip"


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    username: str | None = None,
    password: str | None = None,
) -> tuple[Client, httpx.Client, MemorySessionStore]:
    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS, whoosh_id=WHOOSH_ID))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client,
        session_store=store,
        username=username,
        password=password,
    )
    return client, http_client, store


def _steps() -> tuple[WorkoutStep, ...]:
    return (
        WorkoutStep(
            step_type=WorkoutStepType.WARM_UP,
            duration=timedelta(seconds=300),
            power_start=0.5,
            power_end=0.7,
        ),
        WorkoutStep(
            step_type=WorkoutStepType.STEADY,
            duration=timedelta(seconds=120),
            power_start=0.8,
            power_end=0.8,
            cadence_rpm=90,
            messages=(WorkoutMessage(text=MESSAGE, offset=timedelta(seconds=10)),),
        ),
        WorkoutStep(
            step_type=WorkoutStepType.FREE_RIDE,
            duration=timedelta(seconds=60),
        ),
        WorkoutStep(
            step_type=WorkoutStepType.COOL_DOWN,
            duration=timedelta(seconds=180),
            power_start=0.6,
            power_end=0.4,
        ),
    )


def _record(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "Id": 42,
        "Name": TITLE,
        "Description": DESCRIPTION,
        "Time": 60,
        "TSS": 12,
        "IF": 0.7,
        "UnknownKeep": "keep-me",
        "SportsModeType": 0,
        "WorkoutStepsArray": [
            {
                "Id": 1,
                "StepType": "E_Normal",
                "Time": 60,
                "Power": 0.75,
                "StartPower": 0,
                "EndPower": 0,
                "Rpm": 0,
                "FlatRoad": 3,
                "IntervalId": 9,
                "ShowAveragePower": True,
                "WorkoutMessage": [],
            }
        ],
    }
    payload.update(overrides)
    return payload


def _zip_bytes(records: list[dict[str, object]] | None = None) -> bytes:
    items = [_record()] if records is None else records
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for index, record in enumerate(items):
            archive.writestr(f"folder/{index}.json", json.dumps(record))
    return buffer.getvalue()


def _list_body(count: int, url: str | None = ZIP_URL) -> dict[str, object]:
    return {"status": True, "data": {"workoutCount": count, "workoutZipUrl": url}}


def _write_ok() -> dict[str, object]:
    return {"status": True, "message": "ok", "display": False}


class _Server:
    def __init__(self, records: list[dict[str, object]] | None = None) -> None:
        self.records = [_record()] if records is None else [dict(item) for item in records]
        self.posts: list[dict[str, object]] = []
        self.deletes: list[str] = []
        self.reads = 0
        self.reject_write_once = False
        self.write_status = 201
        self.write_error: Exception | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == CUSTOM_PATH and request.method == "GET":
            self.reads += 1
            if not self.records:
                return httpx.Response(200, json=_list_body(0, None))
            return httpx.Response(200, json=_list_body(len(self.records)))
        if str(request.url) == ZIP_URL:
            assert "Authorization" not in request.headers
            return httpx.Response(200, content=_zip_bytes(self.records))
        if request.url.path == CUSTOM_WRITE_PATH and request.method == "POST":
            if self.write_error is not None:
                raise self.write_error
            if self.reject_write_once:
                self.reject_write_once = False
                return httpx.Response(401)
            if self.write_status != 201:
                return httpx.Response(self.write_status)
            payload = json.loads(request.content)
            assert isinstance(payload, dict)
            self.posts.append(payload)
            workouts = payload["WorkoutsData"]
            assert isinstance(workouts, list)
            sent = workouts[0]
            assert isinstance(sent, dict)
            workout_id = sent["Id"]
            self.records = [item for item in self.records if item.get("Id") != workout_id]
            self.records.append(sent)
            return httpx.Response(201, json=_write_ok())
        if request.method == "DELETE" and "/custom-workout-upload/0/" in request.url.path:
            self.deletes.append(request.url.path.rsplit("/", 1)[-1])
            return httpx.Response(200, json=_write_ok())
        raise AssertionError(f"unexpected {request.method} {request.url.path}")


def test_create_custom_workout_sends_exact_body(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mywhoosh_api_client._client.time.time", lambda: 1_700_000_000)
    server = _Server(records=[])
    client, http_client, _store = _client(server.handler)
    created = client.create_custom_workout(title=TITLE, steps=_steps(), description=DESCRIPTION)
    expected = custom_write_body(
        build_custom_workout(
            1_700_000_000,
            title=TITLE,
            description=DESCRIPTION,
            steps=_steps(),
        )
    )
    assert server.posts == [expected]
    assert created.id == "1700000000"
    assert created.title == TITLE
    assert created.steps == _steps()
    assert created.duration == timedelta(seconds=660)
    client.close()
    http_client.close()


def test_two_creates_in_one_second_get_different_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mywhoosh_api_client._client.time.time", lambda: 1_700_000_000)
    server = _Server(records=[])
    client, http_client, _store = _client(server.handler)
    first = client.create_custom_workout(title=TITLE, steps=_steps())
    second = client.create_custom_workout(title=NEW_TITLE, steps=_steps())
    assert first.id == "1700000000"
    assert second.id == "1700000001"
    client.close()
    http_client.close()


def test_update_clears_description_and_keeps_steps() -> None:
    server = _Server()
    client, http_client, _store = _client(server.handler)
    updated = client.update_custom_workout(WORKOUT_ID, description="")
    sent = server.posts[0]["WorkoutsData"]
    assert isinstance(sent, list)
    body = sent[0]
    assert isinstance(body, dict)
    assert body["Description"] == ""
    assert body["WorkoutStepsArray"] == _record()["WorkoutStepsArray"]
    assert updated.description is None
    client.close()
    http_client.close()


def test_update_keeps_unknown_fields_and_changes_only_title() -> None:
    server = _Server()
    client, http_client, _store = _client(server.handler)
    updated = client.update_custom_workout(WORKOUT_ID, title=NEW_TITLE)
    sent = server.posts[0]["WorkoutsData"]
    assert isinstance(sent, list)
    body = sent[0]
    assert isinstance(body, dict)
    assert body["Name"] == NEW_TITLE
    assert body["UnknownKeep"] == "keep-me"
    assert "SportsModeType" not in body
    assert body["WorkoutStepsArray"] == _record()["WorkoutStepsArray"]
    assert body["IF"] == 0.7
    assert updated.title == NEW_TITLE
    assert updated.steps[0].power_start == 0.75
    client.close()
    http_client.close()


def test_update_missing_workout_does_not_post() -> None:
    server = _Server(records=[])
    client, http_client, _store = _client(server.handler)
    with pytest.raises(WorkoutNotFoundError, match="custom workout was not found") as caught:
        client.update_custom_workout(WORKOUT_ID, title=NEW_TITLE)
    assert WORKOUT_ID not in str(caught.value)
    assert server.posts == []
    client.close()
    http_client.close()


def test_update_without_fields_raises_before_request() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler)
    with pytest.raises(ValueError, match="title, description or steps"):
        client.update_custom_workout(WORKOUT_ID)
    client.close()
    http_client.close()


def test_delete_custom_workout_does_not_read() -> None:
    server = _Server()
    client, http_client, _store = _client(server.handler)
    client.delete_custom_workout(WORKOUT_ID)
    assert server.reads == 0
    assert server.deletes == [WORKOUT_ID]
    client.close()
    http_client.close()


PLAN_NAME = "Secret training plan"


def _delete_handler(body: dict[str, object]) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE" and "/custom-workout-upload/0/" in request.url.path:
            return httpx.Response(200, json=body)
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    return handler


def test_delete_error_true_with_data_is_response_error() -> None:
    client, http_client, _store = _client(
        _delete_handler({"error": True, "data": [PLAN_NAME], "message": PLAN_NAME})
    )
    with pytest.raises(ResponseError, match="delete was refused") as caught:
        client.delete_custom_workout(WORKOUT_ID)
    assert PLAN_NAME not in str(caught.value)
    assert not isinstance(caught.value, WriteOutcomeUnknownError)
    client.close()
    http_client.close()


def test_delete_error_true_without_data_is_response_error() -> None:
    client, http_client, _store = _client(_delete_handler({"error": True}))
    with pytest.raises(ResponseError, match="delete was refused"):
        client.delete_custom_workout(WORKOUT_ID)
    client.close()
    http_client.close()


def test_delete_error_false_succeeds() -> None:
    client, http_client, _store = _client(
        _delete_handler({"status": True, "error": False, "message": "ok"})
    )
    client.delete_custom_workout(WORKOUT_ID)
    client.close()
    http_client.close()


def test_delete_error_true_with_status_false_is_response_error() -> None:
    client, http_client, _store = _client(
        _delete_handler({"error": True, "status": False, "data": [PLAN_NAME]})
    )
    with pytest.raises(ResponseError, match="delete was refused") as caught:
        client.delete_custom_workout(WORKOUT_ID)
    assert PLAN_NAME not in str(caught.value)
    client.close()
    http_client.close()


def test_delete_error_true_with_code_500_is_response_error() -> None:
    client, http_client, _store = _client(
        _delete_handler({"error": True, "code": 500, "data": [PLAN_NAME]})
    )
    with pytest.raises(ResponseError, match="delete was refused") as caught:
        client.delete_custom_workout(WORKOUT_ID)
    assert PLAN_NAME not in str(caught.value)
    client.close()
    http_client.close()


def test_delete_error_true_with_body_401_relogs() -> None:
    calls = {"login": 0, "delete": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(
                200,
                json={"Success": True, "AccessToken": "fresh-token", "WhooshId": WHOOSH_ID},
            )
        if request.method == "DELETE" and "/custom-workout-upload/0/" in request.url.path:
            calls["delete"] += 1
            if calls["delete"] == 1:
                return httpx.Response(
                    200,
                    json={"error": True, "code": 401, "data": [PLAN_NAME]},
                )
            return httpx.Response(200, json=_write_ok())
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS, whoosh_id=WHOOSH_ID))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client, session_store=store, username=USERNAME, password=CALLER_VALUE
    )
    client.delete_custom_workout(WORKOUT_ID)
    assert calls["login"] == 1
    assert calls["delete"] == 2
    client.close()
    http_client.close()


def test_create_retries_once_after_rejected_token_with_same_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("mywhoosh_api_client._client.time.time", lambda: 1_700_000_000)
    calls = {"login": 0}
    server = _Server(records=[])
    server.reject_write_once = True

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(
                200,
                json={"Success": True, "AccessToken": "fresh-token", "WhooshId": WHOOSH_ID},
            )
        return server.handler(request)

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS, whoosh_id=WHOOSH_ID))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client, session_store=store, username=USERNAME, password=CALLER_VALUE
    )
    client.login(USERNAME, CALLER_VALUE)
    created = client.create_custom_workout(title=TITLE, steps=_steps())
    assert created.id == "1700000000"
    assert calls["login"] == 2
    assert len(server.posts) == 1
    client.close()
    http_client.close()


def test_create_does_not_retry_after_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mywhoosh_api_client._client.time.time", lambda: 1_700_000_000)
    server = _Server(records=[])
    server.write_error = httpx.TimeoutException("slow")
    client, http_client, _store = _client(server.handler)
    with pytest.raises(WriteOutcomeUnknownError, match="create_custom_workout"):
        client.create_custom_workout(title=TITLE, steps=_steps())
    assert server.posts == []
    client.close()
    http_client.close()


def test_create_5xx_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mywhoosh_api_client._client.time.time", lambda: 1_700_000_000)
    server = _Server(records=[])
    server.write_status = 500
    client, http_client, _store = _client(server.handler)
    with pytest.raises(WriteOutcomeUnknownError, match="create_custom_workout") as caught:
        client.create_custom_workout(title=TITLE, steps=_steps())
    assert isinstance(caught.value.__cause__, APIError)
    assert caught.value.__cause__.status_code == 500
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    ("steps", "match"),
    [
        ((), "at least one step"),
        (
            (
                WorkoutStep(
                    step_type=WorkoutStepType.UNKNOWN,
                    duration=timedelta(seconds=10),
                ),
            ),
            "step 1 step_type",
        ),
        (
            (
                WorkoutStep(
                    step_type=WorkoutStepType.STEADY,
                    duration=timedelta(seconds=10, milliseconds=1),
                    power_start=0.8,
                    power_end=0.8,
                ),
            ),
            "step 1 duration",
        ),
        (
            (
                WorkoutStep(
                    step_type=WorkoutStepType.STEADY,
                    duration=timedelta(seconds=10),
                    power_start=0.8,
                    power_end=0.7,
                ),
            ),
            "step 1 power_start and power_end",
        ),
        (
            (
                WorkoutStep(
                    step_type=WorkoutStepType.FREE_RIDE,
                    duration=timedelta(seconds=10),
                    power_start=0.5,
                ),
            ),
            "step 1 power",
        ),
        (
            (
                WorkoutStep(
                    step_type=WorkoutStepType.STEADY,
                    duration=timedelta(seconds=10),
                    power_start=0,
                    power_end=0,
                ),
            ),
            "step 1 power_start",
        ),
        (
            (
                WorkoutStep(
                    step_type=WorkoutStepType.STEADY,
                    duration=timedelta(seconds=10),
                    power_start=0.8,
                    power_end=0.8,
                    cadence_rpm=0,
                ),
            ),
            "step 1 cadence_rpm",
        ),
        (
            (
                WorkoutStep(
                    step_type=WorkoutStepType.STEADY,
                    duration=timedelta(seconds=10),
                    power_start=0.8,
                    power_end=0.8,
                    messages=(WorkoutMessage(text=MESSAGE, offset=timedelta(seconds=11)),),
                ),
            ),
            "step 1 message 1 offset",
        ),
    ],
)
def test_invalid_steps_raise_before_request(
    steps: tuple[WorkoutStep, ...],
    match: str,
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler)
    with pytest.raises(ValueError, match=match) as caught:
        client.create_custom_workout(title=TITLE, steps=steps)
    assert MESSAGE not in str(caught.value)
    assert "0.8" not in str(caught.value)
    client.close()
    http_client.close()


def test_encoded_steps_round_trip_for_every_type() -> None:
    workout = build_custom_workout(
        7,
        title=TITLE,
        description=DESCRIPTION,
        steps=_steps(),
    )
    parsed = parse_custom_archive(_zip_bytes([workout]), 1)[0]
    assert parsed.steps == _steps()


def test_free_ride_only_metrics_are_zero() -> None:
    workout = build_custom_workout(
        7,
        title=TITLE,
        description=None,
        steps=(
            WorkoutStep(
                step_type=WorkoutStepType.FREE_RIDE,
                duration=timedelta(seconds=60),
            ),
        ),
    )
    assert workout["IF"] == 0
    assert workout["TSS"] == 0


def test_update_steps_reset_service_fields() -> None:
    updated = apply_custom_update(
        _record(),
        title=None,
        description=None,
        steps=_steps(),
    )
    steps = updated["WorkoutStepsArray"]
    assert isinstance(steps, list)
    first = steps[0]
    assert isinstance(first, dict)
    assert first["FlatRoad"] == 0
    assert first["IntervalId"] == 0
    assert first["ShowAveragePower"] is True


def test_next_id_skips_existing_and_issued() -> None:
    assert next_custom_workout_id({10}, {11}, 10) == 12


def test_custom_write_logs_and_errors_omit_private_fields(
    caplog: pytest.LogCaptureFixture,
) -> None:
    server = _Server(records=[])
    client, http_client, _store = _client(server.handler)
    with (
        caplog.at_level(logging.DEBUG, logger="mywhoosh_api_client"),
        pytest.raises(WorkoutNotFoundError) as caught,
    ):
        client.update_custom_workout(WORKOUT_ID, title=NEW_TITLE)
    text = "".join(
        [
            str(caught.value),
            "".join(traceback.format_exception(caught.value)),
            caplog.text,
        ]
    )
    assert WORKOUT_ID not in re.sub(r"line \d+", "line", text)
    assert TITLE not in text
    assert NEW_TITLE not in text
    assert ACCESS not in text
    assert ZIP_URL not in text
    client.close()
    http_client.close()


def test_invalid_title_raises_before_request() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler)
    with pytest.raises(ValueError, match="title"):
        client.create_custom_workout(title=" ", steps=_steps())
    client.close()
    http_client.close()


def test_huge_power_raises_before_request() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler)
    with pytest.raises(ValueError, match="power"):
        client.create_custom_workout(
            title=TITLE,
            steps=(
                WorkoutStep(
                    step_type=WorkoutStepType.STEADY,
                    duration=timedelta(seconds=10),
                    power_start=1e200,
                    power_end=1e200,
                ),
            ),
        )
    client.close()
    http_client.close()


def test_surrogate_text_raises_before_request() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler)
    with pytest.raises(ValueError, match="title") as caught:
        client.create_custom_workout(title="\ud800", steps=_steps())
    assert "\ud800" not in str(caught.value)
    with pytest.raises(ValueError, match="description"):
        client.create_custom_workout(title=TITLE, steps=_steps(), description="\ud800")
    client.close()
    http_client.close()


def test_update_posts_once_after_missing_archive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mywhoosh_api_client._client._sleep", lambda _seconds: None)
    server = _Server()
    zip_calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == ZIP_URL:
            zip_calls["count"] += 1
            if zip_calls["count"] == 1:
                return httpx.Response(404)
        return server.handler(request)

    client, http_client, _store = _client(handler)
    client.update_custom_workout(WORKOUT_ID, title=NEW_TITLE)
    assert len(server.posts) == 1
    assert zip_calls["count"] == 2
    client.close()
    http_client.close()


def test_create_does_not_post_when_archive_stays_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("mywhoosh_api_client._client.time.time", lambda: 1_700_000_000)
    monkeypatch.setattr("mywhoosh_api_client._client._sleep", lambda _seconds: None)
    server = _Server(records=[_record()])

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == ZIP_URL:
            return httpx.Response(404)
        return server.handler(request)

    client, http_client, _store = _client(handler)
    with pytest.raises(APIError) as caught:
        client.create_custom_workout(title=TITLE, steps=_steps())
    assert caught.value.status_code == 404
    assert server.posts == []
    client.close()
    http_client.close()


def test_invalid_workout_id_raises_before_request() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler)
    with pytest.raises(ValueError, match="workout_id"):
        client.delete_custom_workout("042")
    client.close()
    http_client.close()
