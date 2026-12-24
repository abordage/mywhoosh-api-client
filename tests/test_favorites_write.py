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
    FavoriteWorkout,
    RateLimitError,
    RequestRefusedError,
    ResponseError,
    Session,
    TransportError,
    Workout,
    WriteOutcomeUnknownError,
)
from mywhoosh_api_client._favorites import (
    FAVORITE_FILE_NAME,
    FAVORITE_PATH,
    FAVORITE_UPLOAD_PATH,
    favorite_upload_bytes,
)
from mywhoosh_api_client._login import LOGIN_PATH
from mywhoosh_api_client._session import MemorySessionStore

USERNAME = "rider@example.test"
CALLER_VALUE = "secret-password"
ACCESS = "secret-token"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"
WHOOSH_ID = "whoosh-secret-id"
WORKOUT_ID = "42"
OTHER_ID = "7"
TITLE = "Secret favorite title"
NEW_TITLE = "Secret catalog title"


def _catalog(workout_id: str = OTHER_ID, title: str = NEW_TITLE) -> Workout:
    return Workout(
        id=workout_id,
        title=title,
        duration=timedelta(hours=1),
        category="Endurance",
    )


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    username: str | None = None,
    password: str | None = None,
    token: str | None = ACCESS,
    whoosh_id: str | None = WHOOSH_ID,
) -> tuple[Client, httpx.Client, MemorySessionStore]:
    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=token, whoosh_id=whoosh_id))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client,
        session_store=store,
        username=username,
        password=password,
    )
    return client, http_client, store


def _item(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "workoutName": TITLE,
        "workoutId": 42,
        "type": "E_Cycling",
    }
    payload.update(overrides)
    return payload


def _list_body(records: list[object]) -> dict[str, object]:
    return {
        "status": True,
        "message": "ok",
        "display": False,
        "data": {"listOfFavouriteWorkouts": records},
    }


def _write_ok() -> dict[str, object]:
    return {"status": True, "message": "ok", "data": {}}


def _multipart(request: httpx.Request) -> tuple[dict[str, str], str, bytes, str]:
    content_type = request.headers["content-type"]
    assert content_type.startswith("multipart/form-data")
    boundary = content_type.split("boundary=", 1)[1].strip().strip('"')
    fields: dict[str, str] = {}
    filename = ""
    file_body = b""
    file_type = ""
    for part in request.content.split(b"--" + boundary.encode()):
        if b"Content-Disposition" not in part:
            continue
        header, _, body = part.partition(b"\r\n\r\n")
        body = body.removesuffix(b"\r\n")
        text = header.decode()
        if 'name="file"' in text:
            marker = 'filename="'
            start = text.index(marker) + len(marker)
            filename = text[start : text.index('"', start)]
            file_body = body
            for line in text.split("\r\n"):
                if line.lower().startswith("content-type:"):
                    file_type = line.split(":", 1)[1].strip()
        elif 'name="player_id"' in text:
            fields["player_id"] = body.decode()
        elif 'name="type"' in text:
            fields["type"] = body.decode()
    return fields, filename, file_body, file_type


class _Favorites:
    def __init__(self, items: list[dict[str, object]] | None = None) -> None:
        self.items = [_item()] if items is None else [dict(item) for item in items]
        self.reads = 0
        self.writes = 0
        self.uploads: list[bytes] = []
        self.confirm_items: list[dict[str, object]] | None = None
        self.write_status = 200
        self.write_body: dict[str, object] | None = None
        self.write_error: Exception | None = None
        self.reject_write_once = False
        self.reject_read_once = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        if "x-mywhoosh" in {key.lower() for key in request.headers}:
            raise AssertionError("x-mywhoosh sent")
        if request.url.path == FAVORITE_PATH:
            self.reads += 1
            if self.reject_read_once:
                self.reject_read_once = False
                return httpx.Response(401)
            records: list[object] = (
                list(self.confirm_items)
                if self.writes and self.confirm_items is not None
                else list(self.items)
            )
            return httpx.Response(200, json=_list_body(records))
        if request.url.path == FAVORITE_UPLOAD_PATH:
            self.writes += 1
            if self.write_error is not None:
                raise self.write_error
            if self.reject_write_once:
                self.reject_write_once = False
                return httpx.Response(401)
            if self.write_status != 200:
                return httpx.Response(self.write_status)
            fields, filename, file_body, file_type = _multipart(request)
            assert fields == {"player_id": WHOOSH_ID, "type": "favorite"}
            assert filename == FAVORITE_FILE_NAME
            assert file_type == "application/json"
            self.uploads.append(file_body)
            payload = json.loads(file_body)
            stored = payload["listOfFavouriteWorkouts"]
            assert isinstance(stored, list)
            self.items = [dict(item) for item in stored]
            if self.write_body is not None:
                return httpx.Response(200, json=self.write_body)
            return httpx.Response(200, json=_write_ok())
        raise AssertionError(f"unexpected {request.method} {request.url.path}")


def test_add_favorite_workout_appends_numeric_id_and_returns_reread_list() -> None:
    server = _Favorites()
    client, http_client, _store = _client(server.handler)
    workouts = client.add_favorite_workout(_catalog())
    expected = [
        _item(),
        {"workoutName": NEW_TITLE, "workoutId": 7, "type": "E_Cycling"},
    ]
    assert server.uploads == [favorite_upload_bytes(expected)]
    assert workouts == (
        FavoriteWorkout(id=WORKOUT_ID, title=TITLE),
        FavoriteWorkout(id=OTHER_ID, title=NEW_TITLE),
    )
    assert server.reads == 2
    assert server.writes == 1
    client.close()
    http_client.close()


def test_add_favorite_workout_sends_exact_multipart() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == FAVORITE_PATH:
            if seen.get("wrote"):
                return httpx.Response(
                    200,
                    json=_list_body(
                        [
                            _item(),
                            {"workoutName": NEW_TITLE, "workoutId": 7, "type": "E_Cycling"},
                        ]
                    ),
                )
            return httpx.Response(200, json=_list_body([_item()]))
        seen["method"] = request.method
        seen["host"] = request.url.host
        seen["path"] = request.url.path
        seen["authorization"] = request.headers.get("Authorization")
        seen["query"] = request.url.query
        fields, filename, file_body, file_type = _multipart(request)
        seen["fields"] = fields
        seen["filename"] = filename
        seen["file_body"] = file_body
        seen["file_type"] = file_type
        seen["wrote"] = True
        return httpx.Response(200, json=_write_ok())

    client, http_client, _store = _client(handler)
    client.add_favorite_workout(_catalog())
    expected = favorite_upload_bytes(
        [_item(), {"workoutName": NEW_TITLE, "workoutId": 7, "type": "E_Cycling"}]
    )
    assert seen["method"] == "POST"
    assert seen["host"] == "service20.mywhoosh.com"
    assert seen["path"] == FAVORITE_UPLOAD_PATH
    assert seen["authorization"] == f"Bearer {ACCESS}"
    assert seen["query"] == b""
    assert seen["fields"] == {"player_id": WHOOSH_ID, "type": "favorite"}
    assert seen["filename"] == FAVORITE_FILE_NAME
    assert seen["file_type"] == "application/json"
    assert seen["file_body"] == expected
    client.close()
    http_client.close()


def test_add_favorite_workout_keeps_unknown_field_and_string_id() -> None:
    original = _item(workoutId="42", extra="keep-me")
    server = _Favorites([original])
    client, http_client, _store = _client(server.handler)
    client.add_favorite_workout(_catalog())
    payload = json.loads(server.uploads[0])
    assert payload["listOfFavouriteWorkouts"][0] == original
    assert payload["listOfFavouriteWorkouts"][0]["workoutId"] == "42"
    client.close()
    http_client.close()


def test_second_add_favorite_workout_does_not_write() -> None:
    server = _Favorites()
    client, http_client, _store = _client(server.handler)
    first = client.add_favorite_workout(_catalog())
    second = client.add_favorite_workout(_catalog())
    assert first == second
    assert server.writes == 1
    client.close()
    http_client.close()


def test_remove_favorite_workout_writes_remaining_items() -> None:
    server = _Favorites(
        [
            _item(workoutId=7, workoutName="Second"),
            _item(),
        ]
    )
    client, http_client, _store = _client(server.handler)
    workouts = client.remove_favorite_workout(OTHER_ID)
    assert server.uploads == [favorite_upload_bytes([_item()])]
    assert workouts == (FavoriteWorkout(id=WORKOUT_ID, title=TITLE),)
    client.close()
    http_client.close()


def test_remove_only_favorite_workout_sends_empty_list() -> None:
    server = _Favorites()
    client, http_client, _store = _client(server.handler)
    workouts = client.remove_favorite_workout(WORKOUT_ID)
    assert server.uploads == [favorite_upload_bytes([])]
    assert workouts == ()
    client.close()
    http_client.close()


def test_remove_missing_favorite_workout_does_not_write() -> None:
    server = _Favorites()
    client, http_client, _store = _client(server.handler)
    workouts = client.remove_favorite_workout(OTHER_ID)
    assert workouts == (FavoriteWorkout(id=WORKOUT_ID, title=TITLE),)
    assert server.writes == 0
    client.close()
    http_client.close()


def test_broken_favorite_item_does_not_write() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == FAVORITE_UPLOAD_PATH:
            raise AssertionError("write must not be sent")
        return httpx.Response(200, json=_list_body([_item(workoutId="")]))

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match=r"workout_id"):
        client.add_favorite_workout(_catalog())
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "workout",
    [
        "42",
        CustomWorkout(id=OTHER_ID, title=NEW_TITLE, duration=timedelta(hours=1)),
        _catalog("42a"),
        _catalog(" 42"),
        _catalog("042"),
        _catalog("0" * 20),
        _catalog("1" * 5000),
        _catalog(title="   "),
    ],
)
def test_add_favorite_workout_rejects_invalid_arguments(workout: object) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler)
    with pytest.raises(ValueError, match=r"Workout|workout id|title"):
        client.add_favorite_workout(workout)  # type: ignore[arg-type]
    client.close()
    http_client.close()


def test_remove_favorite_workout_rejects_invalid_id() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler)
    message = "workout id must be a decimal number without leading zeros and at most 19 digits"
    with pytest.raises(ValueError, match=message):
        client.remove_favorite_workout("nope")
    with pytest.raises(ValueError, match=message):
        client.remove_favorite_workout("042")
    with pytest.raises(ValueError, match=message):
        client.remove_favorite_workout("1" * 5000)
    client.close()
    http_client.close()


def test_add_favorite_workout_does_not_retry_timeout() -> None:
    server = _Favorites()
    server.write_error = httpx.TimeoutException("timeout")
    client, http_client, _store = _client(server.handler)
    with pytest.raises(WriteOutcomeUnknownError, match="add_favorite_workout"):
        client.add_favorite_workout(_catalog())
    assert server.writes == 1
    client.close()
    http_client.close()


def test_add_favorite_workout_does_not_retry_rate_limit() -> None:
    server = _Favorites()
    server.write_status = 429
    client, http_client, _store = _client(server.handler)
    with pytest.raises(RateLimitError):
        client.add_favorite_workout(_catalog())
    assert server.writes == 1
    client.close()
    http_client.close()


def test_add_favorite_workout_does_not_retry_server_error() -> None:
    server = _Favorites()
    server.write_status = 503
    client, http_client, _store = _client(server.handler)
    with pytest.raises(WriteOutcomeUnknownError, match="add_favorite_workout") as caught:
        client.add_favorite_workout(_catalog())
    assert isinstance(caught.value.__cause__, APIError)
    assert caught.value.__cause__.status_code == 503
    assert server.writes == 1
    client.close()
    http_client.close()


def test_add_favorite_workout_status_false_is_write_outcome_unknown() -> None:
    server = _Favorites()
    server.write_body = {"status": False, "code": 200, "data": {}}
    client, http_client, _store = _client(server.handler)
    with pytest.raises(WriteOutcomeUnknownError, match="add_favorite_workout") as caught:
        client.add_favorite_workout(_catalog())
    assert isinstance(caught.value.__cause__, RequestRefusedError)
    client.close()
    http_client.close()


def test_add_favorite_workout_unconfirmed_ids_raise_response_error() -> None:
    server = _Favorites()
    server.confirm_items = [_item()]
    client, http_client, _store = _client(server.handler)
    with pytest.raises(WriteOutcomeUnknownError, match="add_favorite_workout") as caught:
        client.add_favorite_workout(_catalog())
    assert isinstance(caught.value.__cause__, ResponseError)
    client.close()
    http_client.close()


def test_add_favorite_workout_retries_once_after_rejected_token() -> None:
    calls = {"login": 0}
    server = _Favorites()
    server.reject_write_once = True

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(
                200,
                json={
                    "Success": True,
                    "AccessToken": "fresh-token",
                    "WhooshId": WHOOSH_ID,
                },
            )
        return server.handler(request)

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS, whoosh_id=WHOOSH_ID))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client, session_store=store, username=USERNAME, password=CALLER_VALUE
    )
    client.login(USERNAME, CALLER_VALUE)
    workouts = client.add_favorite_workout(_catalog())
    assert [workout.id for workout in workouts] == [WORKOUT_ID, OTHER_ID]
    assert calls["login"] == 2
    assert server.reads == 3
    assert server.writes == 2
    client.close()
    http_client.close()


def test_favorite_write_logs_and_errors_omit_private_fields(
    caplog: pytest.LogCaptureFixture,
) -> None:
    server = _Favorites()
    server.confirm_items = [_item()]
    client, http_client, _store = _client(server.handler)
    with (
        caplog.at_level(logging.DEBUG, logger="mywhoosh_api_client"),
        pytest.raises(WriteOutcomeUnknownError, match="add_favorite_workout") as caught,
    ):
        client.add_favorite_workout(_catalog())
    text = "".join(
        [
            str(caught.value),
            "".join(traceback.format_exception(caught.value)),
            caplog.text,
        ]
    )
    assert WHOOSH_ID not in text
    assert TITLE not in text
    assert NEW_TITLE not in text
    assert ACCESS not in text
    client.close()
    http_client.close()


def test_missing_whoosh_id_rejects_add_favorite_workout() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler, whoosh_id=None)
    with pytest.raises(AuthenticationError, match="whoosh_id is missing"):
        client.add_favorite_workout(_catalog())
    client.close()
    http_client.close()


def test_closed_client_rejects_remove_favorite_workout() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler)
    client.close()
    with pytest.raises(TransportError, match="client is closed"):
        client.remove_favorite_workout(WORKOUT_ID)
    http_client.close()


def test_remove_favorite_workout_accepts_workout_objects() -> None:
    server = _Favorites(
        [
            _item(workoutId=7, workoutName="Second"),
            _item(),
        ]
    )
    client, http_client, _store = _client(server.handler)
    workouts = client.remove_favorite_workout(_catalog())
    assert workouts == (FavoriteWorkout(id=WORKOUT_ID, title=TITLE),)
    server = _Favorites()
    client.close()
    http_client.close()
    client, http_client, _store = _client(server.handler)
    workouts = client.remove_favorite_workout(FavoriteWorkout(id=WORKOUT_ID, title=TITLE))
    assert workouts == ()
    client.close()
    http_client.close()


def test_remove_favorite_workout_rejects_other_types_without_values() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler)
    with pytest.raises(ValueError, match="Workout, FavoriteWorkout or an id") as caught:
        client.remove_favorite_workout(
            CustomWorkout(id=WORKOUT_ID, title=TITLE, duration=timedelta(hours=1))  # type: ignore[arg-type]
        )
    assert WORKOUT_ID not in str(caught.value)
    assert TITLE not in str(caught.value)
    client.close()
    http_client.close()
