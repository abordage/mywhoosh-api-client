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
    ResponseError,
    Session,
    TransportError,
    Workout,
    WorkoutMessage,
    WorkoutStep,
    WorkoutStepType,
)
from mywhoosh_api_client._login import LOGIN_PATH
from mywhoosh_api_client._session import MemorySessionStore
from mywhoosh_api_client._workouts import LIBRARY_PATH, parse_workout_catalog

USERNAME = "rider@example.test"
CALLER_VALUE = "secret-password"
ACCESS = "secret-token"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"
WHOOSH_ID = "whoosh-secret-id"
WORKOUT_ID = "42"
TITLE = "Secret catalog title"
DESCRIPTION = "Secret catalog description"
ZIP_URL = "https://cdn.example.test/catalog-secret.zip"
CATEGORY_DIR = "Under 35 min_Category_3"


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


def _record(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "Id": 42,
        "Name": TITLE,
        "Description": DESCRIPTION,
        "Time": 1800,
        "TSS": 32.5,
    }
    payload.update(overrides)
    return payload


def _zip_bytes(
    records: list[tuple[str, dict[str, object]]] | None = None,
    extra: list[tuple[str, bytes]] | None = None,
) -> bytes:
    items = (
        [(f"Workouts/Categories/{CATEGORY_DIR}/a.json", _record())] if records is None else records
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, record in items:
            archive.writestr(name, json.dumps(record))
        if extra is not None:
            for extra_name, extra_payload in extra:
                archive.writestr(extra_name, extra_payload)
        archive.writestr("Workouts/WorkoutCategory.json", b"{}")
    return buffer.getvalue()


def _handler(
    zip_payload: bytes | None = None,
    *,
    library: dict[str, object] | None = None,
    zip_headers: dict[str, str] | None = None,
) -> Callable[[httpx.Request], httpx.Response]:
    body = {"MyWhooshWorkoutsZipURL": ZIP_URL} if library is None else library
    archive = _zip_bytes() if zip_payload is None else zip_payload

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LIBRARY_PATH:
            assert request.headers.get("Authorization") == f"Bearer {ACCESS}"
            return httpx.Response(200, json=body)
        if str(request.url) == ZIP_URL:
            assert "Authorization" not in request.headers
            return httpx.Response(200, content=archive, headers=zip_headers)
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    return handler


def test_list_workouts_reads_category_files() -> None:
    client, http_client, _store = _client(_handler())
    workouts = client.list_workouts()
    assert workouts == (
        Workout(
            id=WORKOUT_ID,
            title=TITLE,
            description=DESCRIPTION,
            duration=timedelta(seconds=1800),
            tss=32.5,
            category="Under 35 min",
        ),
    )
    client.close()
    http_client.close()


def test_list_workouts_accepts_nested_zip_url_and_optional_description() -> None:
    archive = _zip_bytes(
        [
            (
                "Workouts/Categories/Tempo_Category_11/b.json",
                {"id": "7", "name": TITLE, "time": 60},
            )
        ]
    )
    client, http_client, _store = _client(
        _handler(archive, library={"data": {"MyWhooshWorkoutsZipURL": ZIP_URL}})
    )
    workouts = client.list_workouts()
    assert workouts[0].id == "7"
    assert workouts[0].description is None
    assert workouts[0].tss is None
    assert workouts[0].category == "Tempo"
    client.close()
    http_client.close()


def test_repr_omits_private_workout_fields() -> None:
    workout = Workout(
        id=WORKOUT_ID,
        title=TITLE,
        description=DESCRIPTION,
        duration=timedelta(seconds=60),
        tss=10,
        category="Tempo",
    )
    text = repr(workout)
    assert text == f"Workout(id={WORKOUT_ID!r}, title={TITLE!r})"
    assert str(workout) == f"id={WORKOUT_ID!r} title={TITLE!r}"
    assert DESCRIPTION not in text
    assert "10" not in text
    assert "Tempo" not in text


def test_workout_logs_and_errors_omit_private_fields(
    caplog: pytest.LogCaptureFixture,
) -> None:
    archive = _zip_bytes([("Workouts/Categories/Tempo_Category_11/b.json", _record(Name=""))])
    client, http_client, _store = _client(_handler(archive))
    with (
        caplog.at_level(logging.DEBUG, logger="mywhoosh_api_client"),
        pytest.raises(ResponseError, match=r"title") as caught,
    ):
        client.list_workouts()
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
    assert ACCESS not in text
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "archive",
    [
        b"not-a-zip",
        _zip_bytes([("Workouts/Categories/Tempo_Category_11/b.json", {"id": 1})]),
        _zip_bytes(
            [
                ("Workouts/Categories/Tempo_Category_11/b.json", _record(id=1)),
                ("Workouts/Categories/Tempo_Category_11/c.json", _record(id=1)),
            ]
        ),
        _zip_bytes([("Workouts/Categories/Tempo_Category_11/b.json", _record(tss=-1))]),
        _zip_bytes([("Workouts/Categories/Tempo_Category_11/b.json", _record(tss="x"))]),
    ],
)
def test_invalid_catalog_archive_raises_response_error(archive: bytes) -> None:
    with pytest.raises(ResponseError):
        parse_workout_catalog(archive)


def test_list_workouts_accepts_a_folder_without_category_suffix() -> None:
    archive = _zip_bytes([("Workouts/Categories/Tempo/b.json", _record())])
    workouts = parse_workout_catalog(archive)
    assert workouts[0].category == "Tempo"


def test_empty_catalog_archive_raises_response_error() -> None:
    archive = _zip_bytes([])
    with pytest.raises(ResponseError, match="library archive has no workouts"):
        parse_workout_catalog(archive)


def test_catalog_rejects_too_many_files(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mywhoosh_api_client._zip.MAX_ZIP_FILES", 1)
    with pytest.raises(ResponseError, match="too many files"):
        parse_workout_catalog(_zip_bytes())


def test_catalog_rejects_a_member_that_is_too_large(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mywhoosh_api_client._zip.MAX_ZIP_MEMBER_BYTES", 8)
    with pytest.raises(ResponseError, match="member is too large"):
        parse_workout_catalog(_zip_bytes())


def test_catalog_rejects_contents_that_are_too_large(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mywhoosh_api_client._zip.MAX_ZIP_UNCOMPRESSED_BYTES", 16)
    archive = _zip_bytes(
        [
            ("Workouts/Categories/Tempo_Category_11/a.json", _record(id=1)),
            ("Workouts/Categories/Tempo_Category_11/b.json", _record(id=2)),
        ]
    )
    with pytest.raises(ResponseError, match="contents are too large"):
        parse_workout_catalog(archive)


def test_damaged_compressed_catalog_raises_response_error() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            f"Workouts/Categories/{CATEGORY_DIR}/a.json",
            json.dumps(_record()),
        )
    payload = bytearray(buffer.getvalue())
    name = f"Workouts/Categories/{CATEGORY_DIR}/a.json".encode()
    start = payload.find(name) + len(name)
    payload[start] ^= 0xFF
    with pytest.raises(ResponseError):
        parse_workout_catalog(bytes(payload))


def test_truncated_catalog_archive_raises_response_error() -> None:
    with pytest.raises(ResponseError):
        parse_workout_catalog(_zip_bytes()[:-20])


def test_huge_catalog_time_raises_response_error() -> None:
    archive = _zip_bytes([("Workouts/Categories/Tempo_Category_11/b.json", _record(time=10**15))])
    with pytest.raises(ResponseError, match="duration"):
        parse_workout_catalog(archive)


def test_catalog_json_integer_digit_limit_raises_response_error() -> None:
    raw = b'{"id": 1, "name": "x", "time": ' + b"1" * 5000 + b"}"
    archive = _zip_bytes(extra=[("Workouts/Categories/Tempo_Category_11/b.json", raw)], records=[])
    with pytest.raises(ResponseError):
        parse_workout_catalog(archive)


def test_missing_zip_url_raises_response_error() -> None:
    client, http_client, _store = _client(_handler(library={"SecretForeignKey": "nope"}))
    with pytest.raises(ResponseError, match="MyWhooshWorkoutsZipURL"):
        client.list_workouts()
    client.close()
    http_client.close()


def test_body_code_401_rejects_the_token() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": False, "code": 401})

    client, http_client, _store = _client(handler)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client.list_workouts()
    client.close()
    http_client.close()


def test_body_code_401_with_reauth_logs_in_once_more() -> None:
    calls = {"login": 0, "list": 0}
    archive = _zip_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(
                200,
                json={
                    "Success": True,
                    "AccessToken": ACCESS,
                    "WhooshId": WHOOSH_ID,
                },
            )
        if request.url.path == LIBRARY_PATH:
            calls["list"] += 1
            if calls["list"] == 1:
                return httpx.Response(200, json={"status": False, "code": 401})
            return httpx.Response(200, json={"MyWhooshWorkoutsZipURL": ZIP_URL})
        if str(request.url) == ZIP_URL:
            return httpx.Response(200, content=archive)
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS, whoosh_id=WHOOSH_ID))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client, session_store=store, username=USERNAME, password=CALLER_VALUE
    )
    client.login(USERNAME, CALLER_VALUE)
    workouts = client.list_workouts()
    assert len(workouts) == 1
    assert calls == {"login": 2, "list": 2}
    client.close()
    http_client.close()


def test_zip_request_omits_cookies() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LIBRARY_PATH:
            return httpx.Response(200, json={"MyWhooshWorkoutsZipURL": ZIP_URL})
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
    assert len(client.list_workouts()) == 1
    assert seen["cookie"] is None
    assert seen["authorization"] is None
    assert dict(http_client.cookies) == {"sid": "abc"}
    client.close()
    http_client.close()


def test_zip_redirect_is_not_followed() -> None:
    calls = {"zip": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LIBRARY_PATH:
            return httpx.Response(200, json={"MyWhooshWorkoutsZipURL": ZIP_URL})
        calls["zip"] += 1
        return httpx.Response(302, headers={"Location": "https://cdn.example.test/other.zip"})

    client, http_client, _store = _client(handler)
    with pytest.raises(APIError, match="302"):
        client.list_workouts()
    assert calls["zip"] == 1
    client.close()
    http_client.close()


def test_http_401_without_reauth_rejects_the_token() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "denied"})

    client, http_client, _store = _client(handler)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client.list_workouts()
    client.close()
    http_client.close()


def test_http_401_with_reauth_logs_in_once_more() -> None:
    calls = {"login": 0, "list": 0}
    archive = _zip_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(
                200,
                json={
                    "Success": True,
                    "AccessToken": ACCESS,
                    "WhooshId": WHOOSH_ID,
                },
            )
        if request.url.path == LIBRARY_PATH:
            calls["list"] += 1
            if calls["list"] == 1:
                return httpx.Response(401, json={"message": "denied"})
            return httpx.Response(200, json={"MyWhooshWorkoutsZipURL": ZIP_URL})
        if str(request.url) == ZIP_URL:
            return httpx.Response(200, content=archive)
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS, whoosh_id=WHOOSH_ID))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client, session_store=store, username=USERNAME, password=CALLER_VALUE
    )
    client.login(USERNAME, CALLER_VALUE)
    workouts = client.list_workouts()
    assert len(workouts) == 1
    assert calls == {"login": 2, "list": 2}
    client.close()
    http_client.close()


def test_missing_token_rejects_list_workouts() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler, token=None)
    with pytest.raises(AuthenticationError, match="token is missing"):
        client.list_workouts()
    client.close()
    http_client.close()


def test_closed_client_rejects_list_workouts() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler)
    client.close()
    with pytest.raises(TransportError, match="client is closed"):
        client.list_workouts()
    http_client.close()


def test_http_500_raises_api_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"message": "nope"})

    client, http_client, _store = _client(handler)
    with pytest.raises(APIError) as caught:
        client.list_workouts()
    assert caught.value.status_code == 500
    client.close()
    http_client.close()


def test_user_created_workout_keeps_optional_step_defaults() -> None:
    workout = Workout(
        id=WORKOUT_ID,
        title=TITLE,
        duration=timedelta(seconds=60),
        category="Tempo",
    )
    assert workout.intensity_factor is None
    assert workout.steps == ()


def test_catalog_parses_steps_from_tmap_when_array_is_empty() -> None:
    archive = _zip_bytes(
        [
            (
                "Workouts/Categories/Tempo_Category_11/b.json",
                _record(
                    IF=0.75,
                    WorkoutStepsArray=[],
                    WorkoutStepsTMap=[
                        {
                            "Id": 2,
                            "StepType": "E_Normal",
                            "Time": 60,
                            "Power": 0.8,
                            "Rpm": 0,
                            "WorkoutMessage": [{"message": "hold", "time": 5}],
                        },
                        {
                            "Id": 1,
                            "StepType": "E_WarmUp",
                            "Time": 30,
                            "StartPower": 0.4,
                            "EndPower": 0.6,
                            "Rpm": 90,
                        },
                    ],
                ),
            )
        ]
    )
    workout = parse_workout_catalog(archive)[0]
    assert workout.intensity_factor == 0.75
    assert workout.steps == (
        WorkoutStep(
            step_type=WorkoutStepType.WARM_UP,
            duration=timedelta(seconds=30),
            power_start=0.4,
            power_end=0.6,
            cadence_rpm=90,
        ),
        WorkoutStep(
            step_type=WorkoutStepType.STEADY,
            duration=timedelta(seconds=60),
            power_start=0.8,
            power_end=0.8,
            cadence_rpm=None,
            messages=(WorkoutMessage(text="hold", offset=timedelta(seconds=5)),),
        ),
    )


def test_catalog_orders_workout_steps_by_numeric_id() -> None:
    archive = _zip_bytes(
        [
            (
                "Workouts/Categories/Tempo_Category_11/b.json",
                _record(
                    WorkoutSteps={
                        "10": {
                            "Id": 10,
                            "StepType": "E_CoolDown",
                            "Time": 20,
                            "StartPower": 0.5,
                            "EndPower": 0.3,
                        },
                        "2": {
                            "Id": 2,
                            "StepType": "E_FreeRide",
                            "Time": 15,
                            "Power": 0,
                        },
                    }
                ),
            )
        ]
    )
    steps = parse_workout_catalog(archive)[0].steps
    assert [step.step_type for step in steps] == [
        WorkoutStepType.FREE_RIDE,
        WorkoutStepType.COOL_DOWN,
    ]
    assert steps[0].power_start is None
    assert steps[0].power_end is None


def test_catalog_archive_skips_unrelated_large_and_damaged_files() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "Workouts/Categories/Tempo_Category_11/b.json",
            json.dumps(_record()),
        )
        archive.writestr("Workouts/other.bin", b"x" * 32)
        archive.writestr("Workouts/broken.bin", b"yyyy")
    payload = bytearray(buffer.getvalue())
    name = b"Workouts/broken.bin"
    start = payload.find(name) + len(name)
    payload[start] ^= 0xFF
    workouts = parse_workout_catalog(bytes(payload))
    assert len(workouts) == 1


def test_catalog_rejects_zero_duration() -> None:
    archive = _zip_bytes([("Workouts/Categories/Tempo_Category_11/b.json", _record(Time=0))])
    with pytest.raises(ResponseError, match="duration"):
        parse_workout_catalog(archive)


def test_catalog_unknown_step_type_is_unknown() -> None:
    archive = _zip_bytes(
        [
            (
                "Workouts/Categories/Tempo_Category_11/b.json",
                _record(
                    WorkoutStepsArray=[
                        {
                            "Id": 1,
                            "StepType": "E_Future",
                            "Time": 10,
                            "Power": 0.9,
                        }
                    ]
                ),
            )
        ]
    )
    step = parse_workout_catalog(archive)[0].steps[0]
    assert step.step_type is WorkoutStepType.UNKNOWN
    assert step.power_start is None
    assert step.power_end is None
