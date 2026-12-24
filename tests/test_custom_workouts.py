import json
import logging
import traceback
from collections.abc import Callable
from datetime import timedelta

import httpx
import pytest

from mywhoosh_api_client import (
    APIError,
    AuthenticationError,
    Client,
    CustomWorkout,
    ResponseError,
    Session,
    TransportError,
    WorkoutMessage,
    WorkoutStep,
    WorkoutStepType,
)
from mywhoosh_api_client._custom import CUSTOM_PATH, parse_custom_records
from mywhoosh_api_client._login import LOGIN_PATH
from mywhoosh_api_client._session import MemorySessionStore

USERNAME = "rider@example.test"
CALLER_VALUE = "secret-password"
ACCESS = "secret-token"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"
WHOOSH_ID = "whoosh-secret-id"
WORKOUT_ID = "42"
TITLE = "Secret custom title"
DESCRIPTION = "Secret custom description"
MESSAGE = "Secret custom message"
USER_ID = "user-secret-id"


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    username: str | None = None,
    password: str | None = None,
    token: str | None = ACCESS,
) -> tuple[Client, httpx.Client, MemorySessionStore]:
    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=token, whoosh_id=WHOOSH_ID))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client,
        session_store=store,
        username=username,
        password=password,
    )
    return client, http_client, store


def _step(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "Id": 1,
        "StepType": "E_Normal",
        "Time": 60,
        "Power": 0.75,
        "StartPower": 0,
        "EndPower": 0,
        "Rpm": 0,
        "WorkoutMessage": [{"id": 1, "message": MESSAGE, "time": 5}],
    }
    payload.update(overrides)
    return payload


def _record(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "WorkoutId": 42,
        "Name": TITLE,
        "Description": DESCRIPTION,
        "Time": 60,
        "TSS": 12,
        "IF": 0.7,
        "UserId": USER_ID,
        "_id": "mongo-secret",
        "createdAt": "2026-01-01T00:00:00.000Z",
        "updatedAt": "2026-01-01T00:00:00.000Z",
        "WorkoutStepsArray": [_step()],
    }
    payload.update(overrides)
    return payload


def _list_body(records: list[object] | None = None) -> dict[str, object]:
    data: list[object] = [_record()] if records is None else records
    return {"status": True, "data": data}


def _handler(
    records: list[object] | None = None,
    *,
    listing: dict[str, object] | None = None,
) -> Callable[[httpx.Request], httpx.Response]:
    body = _list_body(records) if listing is None else listing

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == CUSTOM_PATH:
            assert request.url.host == "coaching.mywhoosh.com"
            assert request.headers.get("Authorization") == f"Bearer {ACCESS}"
            return httpx.Response(200, json=body)
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    return handler


def _parse(records: list[object]) -> tuple[CustomWorkout, ...]:
    payload = json.dumps(_list_body(records)).encode()
    return tuple(item.workout for item in parse_custom_records(payload))


def test_list_custom_workouts_reads_one_object_per_item() -> None:
    client, http_client, _store = _client(_handler())
    workouts = client.list_custom_workouts()
    assert workouts == (
        CustomWorkout(
            id=WORKOUT_ID,
            title=TITLE,
            description=DESCRIPTION,
            duration=timedelta(seconds=60),
            tss=12,
            intensity_factor=0.7,
            steps=(
                WorkoutStep(
                    step_type=WorkoutStepType.STEADY,
                    duration=timedelta(seconds=60),
                    power_start=0.75,
                    power_end=0.75,
                    cadence_rpm=None,
                    messages=(WorkoutMessage(text=MESSAGE, offset=timedelta(seconds=5)),),
                ),
            ),
        ),
    )
    client.close()
    http_client.close()


def test_empty_list_returns_empty_tuple() -> None:
    client, http_client, _store = _client(_handler([]))
    assert client.list_custom_workouts() == ()
    client.close()
    http_client.close()


def test_string_workout_id_is_kept() -> None:
    records = parse_custom_records(json.dumps(_list_body([_record(WorkoutId="42")])).encode())
    assert records[0].workout.id == WORKOUT_ID
    assert records[0].raw["Id"] == "42"


def test_list_record_without_id_uses_workout_id() -> None:
    records = parse_custom_records(json.dumps(_list_body([_record()])).encode())
    assert records[0].workout.id == WORKOUT_ID
    assert records[0].raw["Id"] == 42
    assert "WorkoutId" not in records[0].raw
    assert "UserId" not in records[0].raw
    assert "_id" not in records[0].raw
    assert "createdAt" not in records[0].raw
    assert "updatedAt" not in records[0].raw
    assert records[0].raw["Environment"] == "E_Outside"
    assert records[0].raw["ScheduledDate"] == ""
    assert records[0].raw["WokoutAssociationId"] == 0


def test_case_insensitive_step_fields_and_warmup_powers() -> None:
    workout = _parse(
        [
            {
                "workoutid": 7,
                "name": TITLE,
                "time": 40,
                "workoutstepsarray": [
                    {
                        "id": 1,
                        "steptype": "e_warmup",
                        "time": 40,
                        "startpower": 0.4,
                        "endpower": 0.6,
                        "rpm": 80,
                    }
                ],
            }
        ]
    )[0]
    assert workout.id == "7"
    assert workout.steps[0].step_type is WorkoutStepType.WARM_UP
    assert workout.steps[0].power_start == 0.4
    assert workout.steps[0].power_end == 0.6
    assert workout.steps[0].cadence_rpm == 80


def test_duplicate_id_raises_response_error() -> None:
    with pytest.raises(ResponseError, match="duplicate workout id"):
        parse_custom_records(json.dumps(_list_body([_record(), _record()])).encode())


@pytest.mark.parametrize("workout_id", [None, True, "", " 42", 1.5])
def test_invalid_workout_id_raises_response_error(workout_id: object) -> None:
    record = _record()
    if workout_id is None:
        del record["WorkoutId"]
    else:
        record["WorkoutId"] = workout_id
    with pytest.raises(ResponseError, match="WorkoutId"):
        parse_custom_records(json.dumps(_list_body([record])).encode())


def test_missing_or_invalid_data_raises_response_error() -> None:
    with pytest.raises(ResponseError, match="data"):
        parse_custom_records(b'{"status": true}')
    with pytest.raises(ResponseError, match="data"):
        parse_custom_records(b'{"status": true, "data": {}}')
    with pytest.raises(ResponseError, match=r"workouts\.0"):
        parse_custom_records(b'{"status": true, "data": ["bad"]}')


def test_list_not_found_is_not_retried() -> None:
    calls = {"list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == CUSTOM_PATH:
            calls["list"] += 1
            return httpx.Response(404)
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    client, http_client, _store = _client(handler)
    with pytest.raises(APIError) as caught:
        client.list_custom_workouts()
    assert caught.value.status_code == 404
    assert calls["list"] == 1
    client.close()
    http_client.close()


def test_repr_omits_private_custom_fields() -> None:
    workout = CustomWorkout(
        id=WORKOUT_ID,
        title=TITLE,
        description=DESCRIPTION,
        duration=timedelta(seconds=60),
        tss=12,
        intensity_factor=0.7,
        steps=(
            WorkoutStep(
                step_type=WorkoutStepType.STEADY,
                duration=timedelta(seconds=60),
                power_start=0.75,
                power_end=0.75,
                messages=(WorkoutMessage(text=MESSAGE, offset=timedelta(seconds=5)),),
            ),
        ),
    )
    text = repr(workout) + repr(workout.steps[0]) + repr(workout.steps[0].messages[0])
    assert repr(workout) == f"CustomWorkout(id={WORKOUT_ID!r})"
    assert str(workout) == f"id={WORKOUT_ID!r}"
    assert TITLE not in text
    assert DESCRIPTION not in text
    assert MESSAGE not in text
    assert "12" not in text
    assert "intensity_factor" not in text


def test_custom_logs_and_errors_omit_private_fields(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client, http_client, _store = _client(_handler([_record(Name="")]))
    with (
        caplog.at_level(logging.DEBUG, logger="mywhoosh_api_client"),
        pytest.raises(ResponseError, match=r"title") as caught,
    ):
        client.list_custom_workouts()
    text = "".join(
        [
            str(caught.value),
            "".join(traceback.format_exception(caught.value)),
            caplog.text,
        ]
    )
    assert TITLE not in text
    assert DESCRIPTION not in text
    assert MESSAGE not in text
    assert ACCESS not in text
    assert USER_ID not in text
    client.close()
    http_client.close()


def test_missing_token_rejects_list_custom_workouts() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler, token=None)
    with pytest.raises(AuthenticationError, match="token is missing"):
        client.list_custom_workouts()
    client.close()
    http_client.close()


def test_closed_client_rejects_list_custom_workouts() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler)
    client.close()
    with pytest.raises(TransportError, match="client is closed"):
        client.list_custom_workouts()
    http_client.close()


def test_http_500_raises_api_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    client, http_client, _store = _client(handler)
    with pytest.raises(APIError) as caught:
        client.list_custom_workouts()
    assert caught.value.status_code == 500
    client.close()
    http_client.close()


def test_body_code_401_with_reauth_logs_in_once_more() -> None:
    calls = {"login": 0, "list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(
                200,
                json={"Success": True, "AccessToken": "fresh-token", "WhooshId": WHOOSH_ID},
            )
        if request.url.path == CUSTOM_PATH:
            calls["list"] += 1
            if calls["list"] == 1:
                return httpx.Response(200, json={"status": False, "code": 401})
            return httpx.Response(200, json=_list_body())
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    client, http_client, _store = _client(handler, username=USERNAME, password=CALLER_VALUE)
    workouts = client.list_custom_workouts()
    assert len(workouts) == 1
    assert calls["login"] == 1
    assert calls["list"] == 2
    client.close()
    http_client.close()


def test_cooldown_and_negative_message_offset() -> None:
    step = _parse(
        [
            _record(
                WorkoutStepsArray=[
                    _step(
                        StepType="E_CoolDown",
                        StartPower=0.5,
                        EndPower=0.3,
                        WorkoutMessage=[{"message": MESSAGE, "time": -1}],
                    )
                ]
            )
        ]
    )[0].steps[0]
    assert step.step_type is WorkoutStepType.COOL_DOWN
    assert step.power_start == 0.5
    assert step.power_end == 0.3
    assert step.messages[0].offset == timedelta(seconds=-1)


def test_steps_array_is_preferred_over_map() -> None:
    step = _parse(
        [
            _record(
                WorkoutStepsArray=[_step(Id=1, StepType="E_FreeRide", Power=0)],
                WorkoutStepsTMap=[_step(Id=1, StepType="E_Normal")],
            )
        ]
    )[0].steps[0]
    assert step.step_type is WorkoutStepType.FREE_RIDE


@pytest.mark.parametrize(
    "record",
    [
        _record(WorkoutStepsArray=["bad"]),
        _record(WorkoutStepsArray=None, WorkoutSteps={"1": "bad"}),
        _record(WorkoutStepsArray="bad"),
        _record(WorkoutStepsArray=[_step(Id=1), _step(Id=1)]),
        _record(WorkoutStepsArray=[_step(Power="x")]),
        _record(WorkoutStepsArray=[_step(Rpm=-1)]),
        _record(WorkoutStepsArray=[_step(WorkoutMessage="bad")]),
        _record(WorkoutStepsArray=[_step(WorkoutMessage=["bad"])]),
        _record(WorkoutStepsArray=[_step(WorkoutMessage=[{"message": MESSAGE, "time": "x"}])]),
        _record(WorkoutStepsArray=[_step(Id=0)]),
        _record(WorkoutStepsArray=[_step(Time=-1)]),
        _record(Time=-1),
        _record(Time=10**15),
    ],
)
def test_invalid_custom_record_raises_response_error(record: dict[str, object]) -> None:
    with pytest.raises(ResponseError):
        parse_custom_records(json.dumps(_list_body([record])).encode())


def test_empty_message_is_skipped() -> None:
    messages = (
        _parse(
            [
                _record(
                    WorkoutStepsArray=[
                        _step(
                            WorkoutMessage=[
                                {"message": "", "time": 1},
                                {"message": MESSAGE, "time": 2},
                            ]
                        )
                    ]
                )
            ]
        )[0]
        .steps[0]
        .messages
    )
    assert messages == (WorkoutMessage(text=MESSAGE, offset=timedelta(seconds=2)),)


def test_zero_duration_custom_workout_is_kept() -> None:
    workout = _parse([_record(Time=0, WorkoutStepsArray=[])])[0]
    assert workout.duration == timedelta(seconds=0)
    assert workout.steps == ()


def test_workout_steps_error_uses_ordinal_not_key() -> None:
    with pytest.raises(ResponseError, match=r"workoutsteps\.0") as caught:
        parse_custom_records(
            json.dumps(
                _list_body([_record(WorkoutStepsArray=None, WorkoutSteps={"secret-key": "bad"})])
            ).encode()
        )
    assert "secret-key" not in str(caught.value)
