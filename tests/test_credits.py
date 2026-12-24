import logging
import traceback
from collections.abc import Callable

import httpx
import pytest

from mywhoosh_api_client import (
    APIError,
    AuthenticationError,
    Client,
    ResponseError,
    Session,
    TransportError,
)
from mywhoosh_api_client._credits import CREDITS_PATH
from mywhoosh_api_client._login import LOGIN_PATH
from mywhoosh_api_client._session import MemorySessionStore

USERNAME = "rider@example.test"
CALLER_VALUE = "secret-password"
ACCESS = "secret-token"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"
WHOOSH_ID = "whoosh-secret-id"


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    token: str | None = ACCESS,
    username: str | None = None,
    password: str | None = None,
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


def _body(credits: object = 3, **overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "CurrentCredits": credits,
        "IsSubscriptionExists": False,
        "UnlockedWorkoutIds": [],
    }
    payload: dict[str, object] = {"status": True, "data": data}
    payload.update(overrides)
    return payload


def test_get_free_workout_slots_returns_current_credits() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == CREDITS_PATH
        return httpx.Response(200, json=_body(4))

    client, http_client, _store = _client(handler)
    assert client.get_free_workout_slots() == 4
    client.close()
    http_client.close()


def test_negative_slots_are_returned() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_body(-2))

    client, http_client, _store = _client(handler)
    assert client.get_free_workout_slots() == -2
    client.close()
    http_client.close()


@pytest.mark.parametrize("credits", [True, False, 1.5, "3", None])
def test_invalid_current_credits_raise_response_error(credits: object) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_body(credits))

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="CurrentCredits") as caught:
        client.get_free_workout_slots()
    assert "1.5" not in str(caught.value)
    assert "secret" not in str(caught.value)
    client.close()
    http_client.close()


def test_missing_data_raises_response_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": True, "data": []})

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="data"):
        client.get_free_workout_slots()
    client.close()
    http_client.close()


def test_missing_current_credits_raise_response_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": True, "data": {"IsSubscriptionExists": False}})

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="CurrentCredits"):
        client.get_free_workout_slots()
    client.close()
    http_client.close()


def test_missing_token_rejects_get_free_workout_slots() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler, token=None)
    with pytest.raises(AuthenticationError, match="token is missing"):
        client.get_free_workout_slots()
    client.close()
    http_client.close()


def test_closed_client_rejects_get_free_workout_slots() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler)
    client.close()
    with pytest.raises(TransportError, match="client is closed"):
        client.get_free_workout_slots()
    http_client.close()


def test_http_500_raises_api_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    client, http_client, _store = _client(handler)
    with pytest.raises(APIError) as caught:
        client.get_free_workout_slots()
    assert caught.value.status_code == 500
    client.close()
    http_client.close()


def test_body_code_401_with_reauth_logs_in_once_more() -> None:
    calls = {"login": 0, "credits": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(
                200,
                json={"Success": True, "AccessToken": "fresh-token", "WhooshId": WHOOSH_ID},
            )
        if request.url.path == CREDITS_PATH:
            calls["credits"] += 1
            if calls["credits"] == 1:
                return httpx.Response(200, json={"status": False, "code": 401})
            return httpx.Response(200, json=_body(1))
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    client, http_client, _store = _client(handler, username=USERNAME, password=CALLER_VALUE)
    assert client.get_free_workout_slots() == 1
    assert calls["login"] == 1
    assert calls["credits"] == 2
    client.close()
    http_client.close()


def test_credits_logs_and_errors_omit_private_fields(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_body("secret-credits"))

    client, http_client, _store = _client(handler)
    with (
        caplog.at_level(logging.DEBUG, logger="mywhoosh_api_client"),
        pytest.raises(ResponseError) as caught,
    ):
        client.get_free_workout_slots()
    text = "".join(
        [
            str(caught.value),
            "".join(traceback.format_exception(caught.value)),
            caplog.text,
        ]
    )
    assert "secret-credits" not in text
    assert ACCESS not in text
    client.close()
    http_client.close()
