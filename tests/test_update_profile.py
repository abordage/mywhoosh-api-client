import json
from collections.abc import Callable

import httpx
import pytest

from mywhoosh_api_client import (
    APIError,
    AuthenticationError,
    Client,
    RateLimitError,
    ResponseError,
    Session,
    TransportError,
)
from mywhoosh_api_client._login import LOGIN_PATH
from mywhoosh_api_client._profile import PROFILE_PATH, PROFILE_WRITE_ACTION
from mywhoosh_api_client._session import MemorySessionStore

USERNAME = "rider@example.test"
CALLER_VALUE = "secret-password"
ACCESS = "secret-token"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"
WHOOSH_ID = "whoosh-secret"
FIRST_NAME = "HiddenFirst"
LAST_NAME = "HiddenLast"
WEIGHT = 72.5
HEIGHT = 178.0
FTP = 240.0
UNKNOWN_NESTED = {"Keep": 1, "Inner": {"Flag": True}}


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    reauth_on_401: bool = False,
    token: str | None = ACCESS,
    whoosh_id: str | None = WHOOSH_ID,
) -> tuple[Client, httpx.Client, MemorySessionStore]:
    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=token, whoosh_id=whoosh_id))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client,
        session_store=store,
        reauth_on_401=reauth_on_401,
    )
    return client, http_client, store


def _profile_body(**overrides: object) -> dict[str, object]:
    profile: dict[str, object] = {
        "Weight": WEIGHT,
        "HeightCm": HEIGHT,
        "Gender": 0,
        "PlayerFirstName": FIRST_NAME,
        "PlayerLastName": LAST_NAME,
        "UnknownProfile": "keep-me",
    }
    personal: dict[str, object] = {
        "FtpPlayer": FTP,
        "MaxPower": 800,
        "MaxHeartRate": 180.0,
        "BestPower5Second": 900,
        "BestPower30Second": 700.0,
        "BestPower1Minute": 500,
        "BestPower3Minute": 400.0,
        "BestPower5Minute": 350,
        "BestPower12Minute": 320.0,
        "BestPower20Minute": 300,
        "BestPower30Minute": 280.0,
        "BestPower60Minute": 0.0,
        "TotalKilometers": 12.5,
        "TotalRideTime": 3600.0,
        "TotalElevation": 50.0,
        "TotalCaloriesBurn": 400.0,
        "PlayerLevel": 4,
        "PlayerXP": 10,
        "Coins": 3,
        "Gems": 1,
        "DobDayId": 2,
        "DobMonthId": 3,
        "DobYearId": 1990,
        "VerifiedWeight": 70.0,
        "VerifiedHeight": 177.0,
        "AlltimePowerpassport": {
            "Power6Second": 850.0,
            "Power30Second": 700.0,
            "Power3Minute": 400.0,
            "Power12Minute": 320.0,
        },
        "UnknownPersonal": UNKNOWN_NESTED,
    }
    payload: dict[str, object] = {
        "PlayerDataStruct": {
            "PlayerProfileStruct": profile,
            "PlayerPersonalStruct": personal,
        },
        "PlayerGameData": {"UnknownGame": {"Nested": 2}},
    }
    payload.update(overrides)
    return payload


def _login_body() -> dict[str, object]:
    return {
        "Success": True,
        "AccessToken": ACCESS,
        "WhooshId": WHOOSH_ID,
    }


def _json_response(payload: dict[str, object]) -> httpx.Response:
    return httpx.Response(200, content=json.dumps(payload, allow_nan=True).encode())


def _player_data(request: httpx.Request) -> dict[str, object]:
    body = json.loads(request.content)
    assert isinstance(body, dict)
    assert body["Action"] == PROFILE_WRITE_ACTION
    player_data = json.loads(body["PlayerData"])
    assert isinstance(player_data, dict)
    return player_data


def _apply_player_data(state: dict[str, object], player_data: dict[str, object]) -> None:
    state.clear()
    state.update(player_data)


def _assert_clean_error(caught: pytest.ExceptionInfo[BaseException]) -> None:
    parts = [str(caught.value)]
    if caught.value.__cause__ is not None:
        parts.append(str(caught.value.__cause__))
    if caught.value.__context__ is not None:
        parts.append(str(caught.value.__context__))
    text = " ".join(parts)
    for secret in (FIRST_NAME, LAST_NAME, "72.5", WHOOSH_ID, ACCESS):
        assert secret not in text
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


def _serve(
    state: dict[str, object],
    *,
    puts: list[httpx.Request],
    reads: list[httpx.Request],
    on_put: Callable[[httpx.Request], httpx.Response] | None = None,
    confirm: Callable[[], httpx.Response] | None = None,
) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "PUT":
            puts.append(request)
            if on_put is not None:
                return on_put(request)
            _apply_player_data(state, _player_data(request))
            return httpx.Response(200, content=b"")
        reads.append(request)
        if confirm is not None and puts:
            return confirm()
        return _json_response(state)

    return handler


def _login_then_update(
    handler: Callable[[httpx.Request], httpx.Response],
) -> tuple[Client, httpx.Client]:
    client, http_client, store = _client(handler, reauth_on_401=True, token=None)
    store.save(Session(device_id=DEVICE_ID))
    client.login(USERNAME, CALLER_VALUE)
    return client, http_client


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"ftp_watts": 241.0}, {"FtpPlayer": 241.0}),
        ({"weight_kg": 71.0}, {"Weight": 71.0}),
        ({"height_cm": 179.0}, {"HeightCm": 179.0}),
        (
            {"ftp_watts": 241.0, "weight_kg": 71.0, "height_cm": 179.0},
            {"FtpPlayer": 241.0, "Weight": 71.0, "HeightCm": 179.0},
        ),
    ],
)
def test_update_profile_writes_only_requested_fields(
    kwargs: dict[str, float],
    expected: dict[str, float],
) -> None:
    original = _profile_body()
    state = json.loads(json.dumps(original))
    puts: list[httpx.Request] = []
    reads: list[httpx.Request] = []
    client, http_client, _store = _client(_serve(state, puts=puts, reads=reads))
    profile = client.update_profile(**kwargs)
    assert len(puts) == 1
    assert puts[0].method == "PUT"
    assert puts[0].url.path.endswith(PROFILE_PATH)
    sent = _player_data(puts[0])
    original_data = original["PlayerDataStruct"]
    sent_data = sent["PlayerDataStruct"]
    assert isinstance(original_data, dict)
    assert isinstance(sent_data, dict)
    original_profile = original_data["PlayerProfileStruct"]
    sent_profile = sent_data["PlayerProfileStruct"]
    original_personal = original_data["PlayerPersonalStruct"]
    sent_personal = sent_data["PlayerPersonalStruct"]
    assert isinstance(original_profile, dict)
    assert isinstance(sent_profile, dict)
    assert isinstance(original_personal, dict)
    assert isinstance(sent_personal, dict)
    for key, value in original_profile.items():
        if key in expected:
            assert sent_profile[key] == expected[key]
        else:
            assert sent_profile[key] == value
    for key, value in original_personal.items():
        if key in expected:
            assert sent_personal[key] == expected[key]
        else:
            assert sent_personal[key] == value
    assert sent["PlayerGameData"] == original["PlayerGameData"]
    assert set(sent) == {"PlayerDataStruct", "PlayerGameData"}
    if "ftp_watts" in kwargs:
        assert profile.ftp_watts == kwargs["ftp_watts"]
    if "weight_kg" in kwargs:
        assert profile.weight_kg == kwargs["weight_kg"]
    if "height_cm" in kwargs:
        assert profile.height_cm == kwargs["height_cm"]
    client.close()
    http_client.close()


def test_matching_values_skip_the_put() -> None:
    state = _profile_body()
    puts: list[httpx.Request] = []
    reads: list[httpx.Request] = []
    client, http_client, _store = _client(_serve(state, puts=puts, reads=reads))
    profile = client.update_profile(ftp_watts=FTP, weight_kg=WEIGHT, height_cm=HEIGHT)
    assert puts == []
    assert len(reads) == 1
    assert profile.ftp_watts == FTP
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"ftp_watts": True},
        {"weight_kg": "72.5"},
        {"height_cm": float("nan")},
        {"ftp_watts": float("inf")},
        {"weight_kg": 0},
        {"height_cm": -1},
    ],
)
def test_invalid_arguments_do_not_send_a_request(kwargs: dict[str, object]) -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(500)

    client, http_client, _store = _client(handler)
    with pytest.raises(ValueError, match=r"ftp_watts|weight_kg|height_cm|at least one") as caught:
        client.update_profile(**kwargs)  # type: ignore[arg-type]
    for secret in ("72.5", "nan", "inf"):
        assert secret not in str(caught.value)
    assert calls["count"] == 0
    client.close()
    http_client.close()


@pytest.mark.parametrize("status", [401, 426])
def test_put_token_rejection_without_reauth_is_not_retried(status: int) -> None:
    state = _profile_body()
    puts: list[httpx.Request] = []
    reads: list[httpx.Request] = []

    def on_put(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status)

    client, http_client, _store = _client(_serve(state, puts=puts, reads=reads, on_put=on_put))
    error: type[BaseException] = AuthenticationError if status == 401 else APIError
    with pytest.raises(error):
        client.update_profile(ftp_watts=241.0)
    assert len(puts) == 1
    assert len(reads) == 1
    client.close()
    http_client.close()


@pytest.mark.parametrize("status", [429, 500])
def test_put_errors_are_not_retried(status: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", lambda _seconds: None)
    state = _profile_body()
    puts: list[httpx.Request] = []
    reads: list[httpx.Request] = []

    def on_put(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status)

    client, http_client, _store = _client(
        _serve(state, puts=puts, reads=reads, on_put=on_put),
        reauth_on_401=True,
    )
    error: type[BaseException] = RateLimitError if status == 429 else APIError
    with pytest.raises(error):
        client.update_profile(ftp_watts=241.0)
    assert len(puts) == 1
    assert len(reads) == 1
    client.close()
    http_client.close()


def test_put_connection_drop_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", lambda _seconds: None)
    state = _profile_body()
    puts: list[httpx.Request] = []
    reads: list[httpx.Request] = []

    def on_put(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    client, http_client, _store = _client(_serve(state, puts=puts, reads=reads, on_put=on_put))
    with pytest.raises(TransportError, match="outcome is unknown") as caught:
        client.update_profile(weight_kg=71.0)
    _assert_clean_error(caught)
    assert "read the profile again" in str(caught.value)
    assert len(puts) == 1
    client.close()
    http_client.close()


@pytest.mark.parametrize("status", [401, 426])
def test_put_token_rejection_with_reauth_retries_once(status: int) -> None:
    state = _profile_body()
    calls = {"login": 0, "put": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        if request.method == "PUT":
            calls["put"] += 1
            if calls["put"] == 1:
                return httpx.Response(status)
            _apply_player_data(state, _player_data(request))
            return httpx.Response(200, content=b"")
        return _json_response(state)

    client, http_client = _login_then_update(handler)
    profile = client.update_profile(ftp_watts=241.0)
    assert profile.ftp_watts == 241.0
    assert calls == {"login": 2, "put": 2}
    client.close()
    http_client.close()


@pytest.mark.parametrize("status", [401, 426])
def test_first_read_reauth_continues_the_update(status: int) -> None:
    state = _profile_body()
    calls = {"login": 0, "read": 0, "put": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        if request.method == "PUT":
            calls["put"] += 1
            _apply_player_data(state, _player_data(request))
            return httpx.Response(200, content=b"")
        calls["read"] += 1
        if calls["read"] == 1:
            return httpx.Response(status)
        return _json_response(state)

    client, http_client = _login_then_update(handler)
    profile = client.update_profile(ftp_watts=241.0)
    assert profile.ftp_watts == 241.0
    assert calls == {"login": 2, "read": 3, "put": 1}
    client.close()
    http_client.close()


def test_confirm_read_426_retries_the_read_without_a_second_put() -> None:
    state = _profile_body()
    calls = {"login": 0, "read": 0, "put": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        if request.method == "PUT":
            calls["put"] += 1
            _apply_player_data(state, _player_data(request))
            return httpx.Response(200, content=b"")
        calls["read"] += 1
        if calls["put"] == 1 and calls["read"] == 2:
            return httpx.Response(426)
        return _json_response(state)

    client, http_client = _login_then_update(handler)
    profile = client.update_profile(ftp_watts=241.0)
    assert profile.ftp_watts == 241.0
    assert calls == {"login": 2, "read": 3, "put": 1}
    client.close()
    http_client.close()


def test_unknown_top_level_key_does_not_write() -> None:
    body = _profile_body()
    body["Extra"] = {"Lost": True}
    puts: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "PUT":
            puts.append(request)
            return httpx.Response(200)
        return _json_response(body)

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="top-level keys") as caught:
        client.update_profile(ftp_watts=241.0)
    _assert_clean_error(caught)
    assert puts == []
    client.close()
    http_client.close()


def test_missing_player_game_data_does_not_write() -> None:
    body = _profile_body()
    del body["PlayerGameData"]
    puts: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "PUT":
            puts.append(request)
            return httpx.Response(200)
        return _json_response(body)

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="top-level keys") as caught:
        client.update_profile(weight_kg=71.0)
    _assert_clean_error(caught)
    assert puts == []
    client.close()
    http_client.close()


def test_player_data_struct_must_be_an_object() -> None:
    body = _profile_body()
    body["PlayerDataStruct"] = []
    puts: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "PUT":
            puts.append(request)
            return httpx.Response(200)
        return _json_response(body)

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="PlayerDataStruct") as caught:
        client.update_profile(weight_kg=71.0)
    _assert_clean_error(caught)
    assert puts == []
    client.close()
    http_client.close()


def test_player_game_data_must_be_an_object() -> None:
    body = _profile_body()
    body["PlayerGameData"] = []
    puts: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "PUT":
            puts.append(request)
            return httpx.Response(200)
        return _json_response(body)

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="PlayerGameData") as caught:
        client.update_profile(weight_kg=71.0)
    _assert_clean_error(caught)
    assert puts == []
    client.close()
    http_client.close()


def test_nan_in_unknown_field_does_not_write() -> None:
    body = _profile_body()
    game = body["PlayerGameData"]
    assert isinstance(game, dict)
    game["UnknownNan"] = float("nan")
    puts: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "PUT":
            puts.append(request)
            return httpx.Response(200)
        return _json_response(body)

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="not valid JSON") as caught:
        client.update_profile(height_cm=179.0)
    _assert_clean_error(caught)
    assert puts == []
    client.close()
    http_client.close()


def test_ignored_write_is_not_confirmed() -> None:
    state = _profile_body()
    puts: list[httpx.Request] = []
    reads: list[httpx.Request] = []

    def on_put(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"")

    client, http_client, _store = _client(_serve(state, puts=puts, reads=reads, on_put=on_put))
    with pytest.raises(
        ResponseError, match="profile update was not confirmed: ftp_watts"
    ) as caught:
        client.update_profile(ftp_watts=241.0)
    _assert_clean_error(caught)
    assert len(puts) == 1
    client.close()
    http_client.close()


def test_rounded_write_is_not_confirmed() -> None:
    state = _profile_body()
    puts: list[httpx.Request] = []
    reads: list[httpx.Request] = []

    def on_put(request: httpx.Request) -> httpx.Response:
        player_data = _player_data(request)
        data = player_data["PlayerDataStruct"]
        assert isinstance(data, dict)
        profile = data["PlayerProfileStruct"]
        assert isinstance(profile, dict)
        profile["Weight"] = 71.0
        _apply_player_data(state, player_data)
        return httpx.Response(200, content=b"")

    client, http_client, _store = _client(_serve(state, puts=puts, reads=reads, on_put=on_put))
    with pytest.raises(
        ResponseError, match="profile update was not confirmed: weight_kg"
    ) as caught:
        client.update_profile(weight_kg=71.4)
    _assert_clean_error(caught)
    client.close()
    http_client.close()


def test_failed_confirm_read_says_write_was_sent() -> None:
    state = _profile_body()
    puts: list[httpx.Request] = []
    reads: list[httpx.Request] = []

    def confirm() -> httpx.Response:
        return httpx.Response(500)

    client, http_client, _store = _client(_serve(state, puts=puts, reads=reads, confirm=confirm))
    with pytest.raises(ResponseError, match="profile update was sent but not confirmed") as caught:
        client.update_profile(height_cm=179.0)
    _assert_clean_error(caught)
    assert len(puts) == 1
    client.close()
    http_client.close()


def test_closed_client_does_not_update() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    client, http_client, _store = _client(handler)
    client.close()
    with pytest.raises(TransportError, match="client is closed"):
        client.update_profile(ftp_watts=241.0)
    http_client.close()


def test_missing_token_does_not_update() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(500)

    client, http_client, _store = _client(handler, token=None)
    with pytest.raises(AuthenticationError, match="token is missing"):
        client.update_profile(ftp_watts=241.0)
    assert calls["count"] == 0
    client.close()
    http_client.close()


def test_missing_whoosh_id_does_not_update() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(500)

    client, http_client, _store = _client(handler, whoosh_id=None)
    with pytest.raises(AuthenticationError, match="whoosh_id"):
        client.update_profile(ftp_watts=241.0)
    assert calls["count"] == 0
    client.close()
    http_client.close()
