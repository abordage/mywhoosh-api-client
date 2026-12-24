import logging
import traceback
from collections.abc import Callable
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from mywhoosh_api_client import (
    APIError,
    AuthenticationError,
    Client,
    FavoriteWorkout,
    RequestRefusedError,
    ResponseError,
    Session,
    TransportError,
)
from mywhoosh_api_client._favorites import FAVORITE_PATH
from mywhoosh_api_client._login import LOGIN_PATH
from mywhoosh_api_client._session import MemorySessionStore

USERNAME = "rider@example.test"
CALLER_VALUE = "secret-password"
ACCESS = "secret-token"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"
WHOOSH_ID = "whoosh-secret-id"
WORKOUT_ID = "42"
TITLE = "Secret favorite title"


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
        "type": "favorite",
    }
    payload.update(overrides)
    return payload


def _body(
    records: list[object] | None = None,
    *,
    status: bool = True,
) -> dict[str, object]:
    items: list[object] = [_item()] if records is None else records
    return {
        "status": status,
        "message": "ok",
        "display": False,
        "data": {"listOfFavouriteWorkouts": items},
    }


def test_list_favorite_workouts_keeps_server_order() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["host"] = request.url.host
        seen["path"] = request.url.path
        seen["method"] = request.method
        seen["authorization"] = request.headers.get("Authorization")
        seen["query"] = parse_qs(urlparse(str(request.url)).query)
        seen["content"] = request.content
        return httpx.Response(
            200,
            json=_body(
                [
                    _item(workoutId=7, workoutName="Second"),
                    _item(workoutId="42", workoutName=TITLE),
                ]
            ),
        )

    client, http_client, _store = _client(handler)
    workouts = client.list_favorite_workouts()
    assert [workout.id for workout in workouts] == ["7", "42"]
    assert workouts[1] == FavoriteWorkout(id=WORKOUT_ID, title=TITLE)
    assert seen["host"] == "service20.mywhoosh.com"
    assert seen["path"] == FAVORITE_PATH
    assert seen["method"] == "POST"
    assert seen["authorization"] == f"Bearer {ACCESS}"
    assert seen["query"] == {"player_id": [WHOOSH_ID], "type": ["favorite"]}
    assert seen["content"] in {b"", None}
    client.close()
    http_client.close()


def test_list_favorite_workouts_treats_empty_title_as_missing() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_body([_item(workoutName="")]))

    client, http_client, _store = _client(handler)
    workouts = client.list_favorite_workouts()
    assert workouts == (FavoriteWorkout(id=WORKOUT_ID, title=None),)
    client.close()
    http_client.close()


def test_list_favorite_workouts_accepts_empty_list() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_body([]))

    client, http_client, _store = _client(handler)
    assert client.list_favorite_workouts() == ()
    client.close()
    http_client.close()


def test_repr_omits_private_favorite_fields() -> None:
    workout = FavoriteWorkout(id=WORKOUT_ID, title=TITLE)
    text = repr(workout)
    assert text == f"FavoriteWorkout(id={WORKOUT_ID!r})"
    assert str(workout) == f"id={WORKOUT_ID!r}"
    assert TITLE not in text


def test_favorite_logs_and_errors_omit_private_fields(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_body([_item(workoutId="")]))

    client, http_client, _store = _client(handler)
    with (
        caplog.at_level(logging.DEBUG, logger="mywhoosh_api_client"),
        pytest.raises(ResponseError, match=r"workout_id") as caught,
    ):
        client.list_favorite_workouts()
    text = "".join(
        [
            str(caught.value),
            "".join(traceback.format_exception(caught.value)),
            caplog.text,
        ]
    )
    assert WHOOSH_ID not in text
    assert TITLE not in text
    assert ACCESS not in text
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "payload",
    [
        {"status": True, "data": {}},
        {"status": True, "data": {"listOfFavouriteWorkouts": ["nope"]}},
        {"status": True, "data": {"listOfFavouriteWorkouts": [_item(workoutId=None)]}},
        {"status": True, "data": {"listOfFavouriteWorkouts": [_item(workoutName=1)]}},
        {"status": True, "data": []},
        {"status": True, "data": {"listOfFavouriteWorkouts": [_item(workoutId=True)]}},
        {"status": True, "data": {"listOfFavouriteWorkouts": [_item(workoutId=1.5)]}},
        {"status": True, "data": {"listOfFavouriteWorkouts": [_item(workoutId="  ")]}},
    ],
)
def test_invalid_favorite_payload_raises_response_error(payload: dict[str, object]) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError):
        client.list_favorite_workouts()
    client.close()
    http_client.close()


def test_body_code_401_rejects_the_token() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"status": False, "code": 401, "data": {"listOfFavouriteWorkouts": []}},
        )

    client, http_client, _store = _client(handler)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client.list_favorite_workouts()
    client.close()
    http_client.close()


def test_body_code_401_with_reauth_logs_in_once_more() -> None:
    calls = {"login": 0, "list": 0}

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
        calls["list"] += 1
        if calls["list"] == 1:
            return httpx.Response(
                200,
                json={"status": False, "code": 401, "data": {"listOfFavouriteWorkouts": []}},
            )
        return httpx.Response(200, json=_body())

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS, whoosh_id=WHOOSH_ID))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client, session_store=store, username=USERNAME, password=CALLER_VALUE
    )
    client.login(USERNAME, CALLER_VALUE)
    workouts = client.list_favorite_workouts()
    assert len(workouts) == 1
    assert calls == {"login": 2, "list": 2}
    client.close()
    http_client.close()


def test_status_false_raises_request_refused_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"status": False, "data": {"listOfFavouriteWorkouts": []}},
        )

    client, http_client, _store = _client(handler)
    with pytest.raises(RequestRefusedError, match="favorite response failed"):
        client.list_favorite_workouts()
    client.close()
    http_client.close()


def test_body_code_500_raises_request_refused_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"status": True, "code": 500, "data": {"listOfFavouriteWorkouts": []}},
        )

    client, http_client, _store = _client(handler)
    with pytest.raises(RequestRefusedError, match="favorite response failed with code 500"):
        client.list_favorite_workouts()
    client.close()
    http_client.close()


def test_http_401_without_reauth_rejects_the_token() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "denied"})

    client, http_client, _store = _client(handler)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client.list_favorite_workouts()
    client.close()
    http_client.close()


def test_http_401_with_reauth_logs_in_once_more() -> None:
    calls = {"login": 0, "list": 0}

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
        calls["list"] += 1
        if calls["list"] == 1:
            return httpx.Response(401, json={"message": "denied"})
        return httpx.Response(200, json=_body())

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS, whoosh_id=WHOOSH_ID))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client, session_store=store, username=USERNAME, password=CALLER_VALUE
    )
    client.login(USERNAME, CALLER_VALUE)
    workouts = client.list_favorite_workouts()
    assert len(workouts) == 1
    assert calls == {"login": 2, "list": 2}
    client.close()
    http_client.close()


def test_missing_whoosh_id_rejects_list_favorite_workouts() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler, whoosh_id=None)
    with pytest.raises(AuthenticationError, match="whoosh_id is missing"):
        client.list_favorite_workouts()
    client.close()
    http_client.close()


def test_missing_token_rejects_list_favorite_workouts() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler, token=None)
    with pytest.raises(AuthenticationError, match="token is missing"):
        client.list_favorite_workouts()
    client.close()
    http_client.close()


def test_closed_client_rejects_list_favorite_workouts() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler)
    client.close()
    with pytest.raises(TransportError, match="client is closed"):
        client.list_favorite_workouts()
    http_client.close()


def test_http_500_raises_api_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"message": "nope"})

    client, http_client, _store = _client(handler)
    with pytest.raises(APIError) as caught:
        client.list_favorite_workouts()
    assert caught.value.status_code == 500
    client.close()
    http_client.close()
