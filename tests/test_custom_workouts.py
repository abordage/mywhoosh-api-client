import io
import json
import logging
import traceback
import zipfile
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
from mywhoosh_api_client._custom import CUSTOM_PATH, parse_custom_archive, parse_custom_list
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
ZIP_URL = "https://cdn.example.test/custom-secret.zip"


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
        "Id": 42,
        "Name": TITLE,
        "Description": DESCRIPTION,
        "Time": 60,
        "TSS": 12,
        "IF": 0.7,
        "WorkoutStepsArray": [_step()],
    }
    payload.update(overrides)
    return payload


def _zip_bytes(
    records: list[tuple[str, dict[str, object]]] | None = None,
    extra: list[tuple[str, bytes]] | None = None,
) -> bytes:
    items = [("folder/a.json", _record())] if records is None else records
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, record in items:
            archive.writestr(name, json.dumps(record))
        if extra is not None:
            for extra_name, extra_payload in extra:
                archive.writestr(extra_name, extra_payload)
    return buffer.getvalue()


def _list_body(
    *,
    count: int = 1,
    url: str | None = ZIP_URL,
) -> dict[str, object]:
    data: dict[str, object] = {"workoutCount": count, "workoutZipUrl": url}
    return {"status": True, "data": data}


def _handler(
    zip_payload: bytes | None = None,
    *,
    listing: dict[str, object] | None = None,
    zip_status: int = 200,
) -> Callable[[httpx.Request], httpx.Response]:
    body = _list_body() if listing is None else listing
    archive = _zip_bytes() if zip_payload is None else zip_payload

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == CUSTOM_PATH:
            assert request.url.host == "coaching.mywhoosh.com"
            assert request.headers.get("Authorization") == f"Bearer {ACCESS}"
            return httpx.Response(200, json=body)
        if str(request.url) == ZIP_URL:
            assert "Authorization" not in request.headers
            if zip_status != 200:
                return httpx.Response(zip_status, content=b"denied")
            return httpx.Response(200, content=archive)
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    return handler


def test_list_custom_workouts_reads_one_object_per_file() -> None:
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


def test_zero_count_skips_zip_download() -> None:
    calls = {"zip": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == CUSTOM_PATH:
            return httpx.Response(200, json=_list_body(count=0, url=ZIP_URL))
        calls["zip"] += 1
        raise AssertionError("zip must not be downloaded")

    client, http_client, _store = _client(handler)
    assert client.list_custom_workouts() == ()
    assert calls["zip"] == 0
    client.close()
    http_client.close()


def test_case_insensitive_step_fields_and_warmup_powers() -> None:
    archive = _zip_bytes(
        [
            (
                "folder/a.json",
                {
                    "id": 7,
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
                },
            )
        ]
    )
    workout = parse_custom_archive(archive, 1)[0]
    assert workout.id == "7"
    assert workout.steps[0].step_type is WorkoutStepType.WARM_UP
    assert workout.steps[0].power_start == 0.4
    assert workout.steps[0].power_end == 0.6
    assert workout.steps[0].cadence_rpm == 80


def test_count_mismatch_raises_response_error() -> None:
    archive = _zip_bytes(
        [
            ("folder/a.json", _record(id=1)),
            ("folder/b.json", _record(id=2)),
        ]
    )
    client, http_client, _store = _client(_handler(archive, listing=_list_body(count=1)))
    with pytest.raises(ResponseError, match="workout count does not match"):
        client.list_custom_workouts()
    client.close()
    http_client.close()


def test_wrapped_json_raises_response_error() -> None:
    archive = _zip_bytes(
        extra=[("folder/a.json", json.dumps({"WorkoutsData": []}).encode())], records=[]
    )
    with pytest.raises(ResponseError):
        parse_custom_archive(archive, 1)


def test_duplicate_id_raises_response_error() -> None:
    archive = _zip_bytes(
        [
            ("folder/a.json", _record(id=1)),
            ("folder/b.json", _record(id=1)),
        ]
    )
    with pytest.raises(ResponseError, match="duplicate workout id"):
        parse_custom_archive(archive, 2)


def test_broken_zip_raises_response_error() -> None:
    with pytest.raises(ResponseError, match="not a ZIP file"):
        parse_custom_archive(b"not-a-zip", 1)


def test_zip_forbidden_raises_api_error() -> None:
    calls = {"list": 0, "zip": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == CUSTOM_PATH:
            calls["list"] += 1
            return httpx.Response(200, json=_list_body())
        if str(request.url) == ZIP_URL:
            calls["zip"] += 1
            return httpx.Response(403, content=b"denied")
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    client, http_client, _store = _client(handler)
    with pytest.raises(APIError) as caught:
        client.list_custom_workouts()
    assert caught.value.status_code == 403
    assert calls == {"list": 1, "zip": 1}
    client.close()
    http_client.close()


def test_list_not_found_is_not_retried() -> None:
    calls = {"list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == CUSTOM_PATH:
            calls["list"] += 1
            return httpx.Response(404)
        raise AssertionError("zip must not be downloaded")

    client, http_client, _store = _client(handler)
    with pytest.raises(APIError) as caught:
        client.list_custom_workouts()
    assert caught.value.status_code == 404
    assert calls["list"] == 1
    client.close()
    http_client.close()


def test_missing_archive_rereads_list_and_new_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mywhoosh_api_client._client._sleep", lambda _seconds: None)
    first_url = ZIP_URL
    second_url = "https://cdn.example.test/custom-secret-2.zip"
    list_calls = 0
    zip_calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal list_calls
        if request.url.path == CUSTOM_PATH:
            list_calls += 1
            url = first_url if list_calls == 1 else second_url
            return httpx.Response(200, json=_list_body(url=url))
        if str(request.url) in {first_url, second_url}:
            assert "Authorization" not in request.headers
            zip_calls.append(str(request.url))
            if str(request.url) == first_url:
                return httpx.Response(404)
            return httpx.Response(200, content=_zip_bytes())
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    client, http_client, _store = _client(handler)
    workouts = client.list_custom_workouts()
    assert len(workouts) == 1
    assert list_calls == 2
    assert zip_calls == [first_url, second_url]
    client.close()
    http_client.close()


def test_missing_archive_stops_after_five_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("mywhoosh_api_client._client._sleep", sleeps.append)
    calls = {"list": 0, "zip": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == CUSTOM_PATH:
            calls["list"] += 1
            return httpx.Response(200, json=_list_body())
        if str(request.url) == ZIP_URL:
            calls["zip"] += 1
            return httpx.Response(404)
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    client, http_client, _store = _client(handler)
    with pytest.raises(APIError) as caught:
        client.list_custom_workouts()
    assert caught.value.status_code == 404
    assert calls == {"list": 5, "zip": 5}
    assert sleeps == [0.5, 1.0, 2.0, 4.0]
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
    archive = _zip_bytes([("folder/a.json", _record(Name=""))])
    client, http_client, _store = _client(_handler(archive))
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
    assert ZIP_URL not in text
    assert TITLE not in text
    assert DESCRIPTION not in text
    assert MESSAGE not in text
    assert ACCESS not in text
    client.close()
    http_client.close()


def test_zip_request_omits_token_and_cookies() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == CUSTOM_PATH:
            return httpx.Response(200, json=_list_body())
        seen["cookie"] = request.headers.get("Cookie")
        seen["authorization"] = request.headers.get("Authorization")
        return httpx.Response(200, content=_zip_bytes())

    http_client = httpx.Client(
        transport=httpx.MockTransport(handler),
        cookies={"sid": "abc"},
    )
    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS, whoosh_id=WHOOSH_ID))
    client = Client(http_client=http_client, session_store=store)
    assert len(client.list_custom_workouts()) == 1
    assert seen["cookie"] is None
    assert seen["authorization"] is None
    assert dict(http_client.cookies) == {"sid": "abc"}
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


def test_custom_zip_limits_use_shared_reader(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mywhoosh_api_client._zip.MAX_ZIP_FILES", 0)
    with pytest.raises(ResponseError, match="too many files"):
        parse_custom_archive(_zip_bytes(), 1)


def test_custom_member_limit_ignores_unrelated_files(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mywhoosh_api_client._zip.MAX_ZIP_MEMBER_BYTES", 400)
    archive = _zip_bytes(extra=[("folder/note.bin", b"x" * 800)])
    assert len(parse_custom_archive(archive, 1)) == 1


def test_custom_archive_skips_non_json_and_directories() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("folder/", b"")
        archive.writestr("folder/note.txt", b"skip")
        archive.writestr("folder/a.json", json.dumps(_record()))
    workouts = parse_custom_archive(buffer.getvalue(), 1)
    assert len(workouts) == 1


def test_custom_list_rejects_incomplete_envelope() -> None:
    with pytest.raises(ResponseError, match="data"):
        parse_custom_list(b'{"status": true}')
    with pytest.raises(ResponseError, match="workoutCount"):
        parse_custom_list(b'{"status": true, "data": {"workoutCount": true}}')
    with pytest.raises(ResponseError, match="workoutZipUrl"):
        parse_custom_list(b'{"status": true, "data": {"workoutCount": 1}}')


def test_cooldown_and_negative_message_offset() -> None:
    archive = _zip_bytes(
        [
            (
                "folder/a.json",
                _record(
                    WorkoutStepsArray=[
                        _step(
                            StepType="E_CoolDown",
                            StartPower=0.5,
                            EndPower=0.3,
                            WorkoutMessage=[{"message": MESSAGE, "time": -1}],
                        )
                    ]
                ),
            )
        ]
    )
    step = parse_custom_archive(archive, 1)[0].steps[0]
    assert step.step_type is WorkoutStepType.COOL_DOWN
    assert step.power_start == 0.5
    assert step.power_end == 0.3
    assert step.messages[0].offset == timedelta(seconds=-1)


def test_steps_array_is_preferred_over_map() -> None:
    archive = _zip_bytes(
        [
            (
                "folder/a.json",
                _record(
                    WorkoutStepsArray=[_step(Id=1, StepType="E_FreeRide", Power=0)],
                    WorkoutStepsTMap=[_step(Id=1, StepType="E_Normal")],
                ),
            )
        ]
    )
    step = parse_custom_archive(archive, 1)[0].steps[0]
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
        _record(Id=True),
        _record(Time=-1),
        _record(Time=10**15),
    ],
)
def test_invalid_custom_record_raises_response_error(record: dict[str, object]) -> None:
    with pytest.raises(ResponseError):
        parse_custom_archive(_zip_bytes([("folder/a.json", record)]), 1)


def test_truncated_custom_archive_raises_response_error() -> None:
    with pytest.raises(ResponseError):
        parse_custom_archive(_zip_bytes()[:-12], 1)


def test_empty_message_is_skipped() -> None:
    archive = _zip_bytes(
        [
            (
                "folder/a.json",
                _record(
                    WorkoutStepsArray=[
                        _step(
                            WorkoutMessage=[
                                {"message": "", "time": 1},
                                {"message": MESSAGE, "time": 2},
                            ]
                        )
                    ]
                ),
            )
        ]
    )
    messages = parse_custom_archive(archive, 1)[0].steps[0].messages
    assert messages == (WorkoutMessage(text=MESSAGE, offset=timedelta(seconds=2)),)


def test_zero_duration_custom_workout_is_kept() -> None:
    archive = _zip_bytes([("folder/a.json", _record(Time=0, WorkoutStepsArray=[]))])
    workout = parse_custom_archive(archive, 1)[0]
    assert workout.duration == timedelta(seconds=0)
    assert workout.steps == ()


def test_custom_archive_skips_unrelated_large_and_damaged_files() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("folder/a.json", json.dumps(_record()))
        archive.writestr("folder/note.bin", b"x" * 32)
        archive.writestr("folder/broken.bin", b"yyyy")
    payload = bytearray(buffer.getvalue())
    name = b"folder/broken.bin"
    start = payload.find(name) + len(name)
    payload[start] ^= 0xFF
    workouts = parse_custom_archive(bytes(payload), 1)
    assert len(workouts) == 1


def test_workout_steps_error_uses_ordinal_not_key() -> None:
    archive = _zip_bytes(
        [("folder/a.json", _record(WorkoutStepsArray=None, WorkoutSteps={"secret-key": "bad"}))]
    )
    with pytest.raises(ResponseError, match=r"workoutsteps\.0") as caught:
        parse_custom_archive(archive, 1)
    assert "secret-key" not in str(caught.value)
