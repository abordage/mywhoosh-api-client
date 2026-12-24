import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager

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
    WriteOutcomeUnknownError,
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


class _StickyStore(MemorySessionStore):
    """Keep the first saved token and ignore later session writes."""

    def __init__(self) -> None:
        super().__init__()
        self._locked = False

    def save(self, session: Session) -> None:
        if self._locked:
            return
        super().save(session)
        if session.access_token is not None:
            self._locked = True


@contextmanager
def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    username: str | None = None,
    password: str | None = None,
    token: str | None = ACCESS,
    whoosh_id: str | None = WHOOSH_ID,
    store: MemorySessionStore | None = None,
) -> Iterator[tuple[Client, MemorySessionStore]]:
    session_store = store if store is not None else MemorySessionStore()
    if store is None:
        session_store.save(Session(device_id=DEVICE_ID, access_token=token, whoosh_id=whoosh_id))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client,
        session_store=session_store,
        username=username,
        password=password,
    )
    try:
        yield client, session_store
    finally:
        client.close()
        http_client.close()


@contextmanager
def _logged_in_client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    store: MemorySessionStore | None = None,
) -> Iterator[Client]:
    session_store = store if store is not None else MemorySessionStore()
    session_store.save(Session(device_id=DEVICE_ID))
    with _client(handler, username=USERNAME, password=CALLER_VALUE, store=session_store) as (
        client,
        _store,
    ):
        client.login(USERNAME, CALLER_VALUE)
        yield client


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


def _assert_clean_chain(caught: pytest.ExceptionInfo[BaseException]) -> None:
    parts = [str(caught.value)]
    cause = caught.value.__cause__
    if cause is not None:
        parts.append(str(cause))
    if caught.value.__context__ is not None:
        parts.append(str(caught.value.__context__))
    text = " ".join(parts)
    for secret in (FIRST_NAME, LAST_NAME, "72.5", WHOOSH_ID, ACCESS, CALLER_VALUE):
        assert secret not in text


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


def _mutate_unknown_key(body: dict[str, object]) -> None:
    body["Extra"] = {"Lost": True}


def _mutate_missing_game(body: dict[str, object]) -> None:
    del body["PlayerGameData"]


def _mutate_data_list(body: dict[str, object]) -> None:
    body["PlayerDataStruct"] = []


def _mutate_game_list(body: dict[str, object]) -> None:
    body["PlayerGameData"] = []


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
    with _client(_serve(state, puts=puts, reads=reads)) as (client, _store):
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


def test_matching_values_skip_the_put() -> None:
    state = _profile_body()
    puts: list[httpx.Request] = []
    reads: list[httpx.Request] = []
    with _client(_serve(state, puts=puts, reads=reads)) as (client, _store):
        profile = client.update_profile(ftp_watts=FTP, weight_kg=WEIGHT, height_cm=HEIGHT)
        assert puts == []
        assert len(reads) == 1
        assert profile.ftp_watts == FTP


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
        {"ftp_watts": 10**400},
    ],
)
def test_invalid_arguments_do_not_send_a_request(kwargs: dict[str, object]) -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(500)

    with _client(handler) as (client, _store):
        with pytest.raises(
            ValueError, match=r"ftp_watts|weight_kg|height_cm|at least one"
        ) as caught:
            client.update_profile(**kwargs)  # type: ignore[arg-type]
        for secret in ("72.5", "nan", "inf"):
            assert secret not in str(caught.value)
        assert calls["count"] == 0


@pytest.mark.parametrize("status", [401, 426])
def test_put_token_rejection_without_reauth_is_not_retried(status: int) -> None:
    state = _profile_body()
    puts: list[httpx.Request] = []
    reads: list[httpx.Request] = []

    def on_put(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status)

    with _client(_serve(state, puts=puts, reads=reads, on_put=on_put)) as (client, _store):
        with pytest.raises(AuthenticationError, match="token was rejected") as caught:
            client.update_profile(ftp_watts=241.0)
        assert isinstance(caught.value.__cause__, APIError)
        assert caught.value.__cause__.status_code == status
        _assert_clean_chain(caught)
        assert len(puts) == 1
        assert len(reads) == 1


@pytest.mark.parametrize("status", [429, 500])
def test_put_errors_are_not_retried(status: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", lambda _seconds: None)
    state = _profile_body()
    puts: list[httpx.Request] = []
    reads: list[httpx.Request] = []

    def on_put(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status)

    with _client(
        _serve(state, puts=puts, reads=reads, on_put=on_put),
        username=USERNAME,
        password=CALLER_VALUE,
    ) as (client, _store):
        error: type[BaseException] = RateLimitError if status == 429 else WriteOutcomeUnknownError
        with pytest.raises(error):
            client.update_profile(ftp_watts=241.0)
        assert len(puts) == 1
        assert len(reads) == 1


@pytest.mark.parametrize("failure", ["drop", "timeout"])
def test_put_transport_failure_is_not_retried(
    failure: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", lambda _seconds: None)
    state = _profile_body()
    puts: list[httpx.Request] = []
    reads: list[httpx.Request] = []

    def on_put(_request: httpx.Request) -> httpx.Response:
        if failure == "timeout":
            raise httpx.ReadTimeout("slow")
        raise httpx.ConnectError("down")

    with _client(_serve(state, puts=puts, reads=reads, on_put=on_put)) as (client, _store):
        if failure == "timeout":
            with pytest.raises(WriteOutcomeUnknownError, match="update_profile") as unknown:
                client.update_profile(weight_kg=71.0)
            _assert_clean_chain(unknown)
            assert isinstance(unknown.value.__cause__, TransportError)
        else:
            with pytest.raises(TransportError, match="connection failed") as dropped:
                client.update_profile(weight_kg=71.0)
            _assert_clean_error(dropped)
        assert len(puts) == 1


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

    with _logged_in_client(handler) as client:
        profile = client.update_profile(ftp_watts=241.0)
        assert profile.ftp_watts == 241.0
        assert calls == {"login": 2, "put": 2}


@pytest.mark.parametrize("status", [401, 426])
def test_second_put_rejection_after_reauth_keeps_the_retry_error(status: int) -> None:
    state = _profile_body()
    calls = {"login": 0, "put": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        if request.method == "PUT":
            calls["put"] += 1
            return httpx.Response(status)
        return _json_response(state)

    with _logged_in_client(handler) as client:
        if status == 401:
            with pytest.raises(AuthenticationError, match="token was rejected") as auth_caught:
                client.update_profile(ftp_watts=241.0)
            assert isinstance(auth_caught.value.__cause__, APIError)
            assert auth_caught.value.__cause__.status_code == 401
            _assert_clean_chain(auth_caught)
        else:
            with pytest.raises(APIError, match="426") as api_caught:
                client.update_profile(ftp_watts=241.0)
            assert api_caught.value.status_code == 426
            _assert_clean_chain(api_caught)
        assert calls == {"login": 2, "put": 2}


def test_first_read_426_without_reauth_raises_authentication_error() -> None:
    puts: list[httpx.Request] = []
    reads: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "PUT":
            puts.append(request)
            return httpx.Response(200, content=b"")
        reads.append(request)
        return httpx.Response(426)

    with _client(handler) as (client, _store):
        with pytest.raises(AuthenticationError, match="token was rejected") as caught:
            client.update_profile(ftp_watts=241.0)
        assert isinstance(caught.value.__cause__, APIError)
        assert caught.value.__cause__.status_code == 426
        _assert_clean_chain(caught)
        assert puts == []
        assert len(reads) == 1


def test_confirm_read_failure_after_put_stays_response_error() -> None:
    state = _profile_body()
    calls = {"read": 0, "put": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "PUT":
            calls["put"] += 1
            _apply_player_data(state, _player_data(request))
            return httpx.Response(200, content=b"")
        calls["read"] += 1
        if calls["put"] == 1:
            return httpx.Response(426)
        return _json_response(state)

    with _client(handler) as (client, _store):
        with pytest.raises(WriteOutcomeUnknownError, match="update_profile") as caught:
            client.update_profile(ftp_watts=241.0)
        _assert_clean_chain(caught)
        assert isinstance(caught.value.__cause__, AuthenticationError)
        assert calls == {"read": 2, "put": 1}


def test_put_401_then_login_timeout_keeps_the_login_error() -> None:
    state = _profile_body()
    calls = {"login": 0, "put": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            if calls["login"] > 1:
                raise httpx.ReadTimeout("slow")
            return httpx.Response(200, json=_login_body())
        if request.method == "PUT":
            calls["put"] += 1
            return httpx.Response(401)
        return _json_response(state)

    with _logged_in_client(handler) as client:
        with pytest.raises(TransportError, match="timed out") as caught:
            client.update_profile(ftp_watts=241.0)
        assert "outcome is unknown" not in str(caught.value)
        assert calls == {"login": 2, "put": 1}


def test_second_put_timeout_after_reauth_leaves_outcome_unknown() -> None:
    state = _profile_body()
    calls = {"login": 0, "put": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        if request.method == "PUT":
            calls["put"] += 1
            if calls["put"] == 1:
                return httpx.Response(401)
            raise httpx.ReadTimeout("slow")
        return _json_response(state)

    with _logged_in_client(handler) as client:
        with pytest.raises(WriteOutcomeUnknownError, match="update_profile") as caught:
            client.update_profile(ftp_watts=241.0)
        _assert_clean_chain(caught)
        assert calls == {"login": 2, "put": 2}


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

    with _logged_in_client(handler) as client:
        profile = client.update_profile(ftp_watts=241.0)
        assert profile.ftp_watts == 241.0
        assert calls == {"login": 2, "read": 3, "put": 1}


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

    with _logged_in_client(handler) as client:
        profile = client.update_profile(ftp_watts=241.0)
        assert profile.ftp_watts == 241.0
        assert calls == {"login": 2, "read": 3, "put": 1}


def test_confirm_reauth_without_saved_session_says_write_was_sent() -> None:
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
        if calls["put"] == 1:
            return httpx.Response(426)
        return _json_response(state)

    with _logged_in_client(handler, store=_StickyStore()) as client:
        with pytest.raises(WriteOutcomeUnknownError, match="update_profile") as caught:
            client.update_profile(ftp_watts=241.0)
        _assert_clean_chain(caught)
        assert calls["put"] == 1
        assert calls["login"] == 2


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (_mutate_unknown_key, "top-level keys"),
        (_mutate_missing_game, "top-level keys"),
        (_mutate_data_list, "PlayerDataStruct"),
        (_mutate_game_list, "PlayerGameData"),
    ],
)
def test_unwritable_profile_shape_does_not_write(
    mutate: Callable[[dict[str, object]], None],
    match: str,
) -> None:
    body = _profile_body()
    mutate(body)
    puts: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "PUT":
            puts.append(request)
            return httpx.Response(200)
        return _json_response(body)

    with _client(handler) as (client, _store):
        with pytest.raises(ResponseError, match=match) as caught:
            client.update_profile(ftp_watts=241.0)
        _assert_clean_error(caught)
        assert puts == []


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

    with _client(handler) as (client, _store):
        with pytest.raises(ResponseError, match="not valid JSON") as caught:
            client.update_profile(height_cm=179.0)
        _assert_clean_error(caught)
        assert puts == []


def test_deep_unknown_field_is_written_back() -> None:
    state = _profile_body()
    game = state["PlayerGameData"]
    assert isinstance(game, dict)
    nested: dict[str, object] = {"Leaf": 1}
    for _ in range(500):
        nested = {"Inner": nested}
    game["Deep"] = nested
    puts: list[httpx.Request] = []
    reads: list[httpx.Request] = []
    with _client(_serve(state, puts=puts, reads=reads)) as (client, _store):
        profile = client.update_profile(height_cm=179.0)
        assert profile.height_cm == 179.0
        assert len(puts) == 1
        sent = _player_data(puts[0])
        sent_game = sent["PlayerGameData"]
        assert isinstance(sent_game, dict)
        assert sent_game["Deep"] == nested


def test_ignored_write_is_not_confirmed() -> None:
    state = _profile_body()
    puts: list[httpx.Request] = []
    reads: list[httpx.Request] = []

    def on_put(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"")

    with _client(_serve(state, puts=puts, reads=reads, on_put=on_put)) as (client, _store):
        with pytest.raises(WriteOutcomeUnknownError, match="update_profile") as caught:
            client.update_profile(ftp_watts=241.0)
        _assert_clean_chain(caught)
        assert isinstance(caught.value.__cause__, ResponseError)
        assert "ftp_watts" in str(caught.value.__cause__)
        assert len(puts) == 1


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

    with _client(_serve(state, puts=puts, reads=reads, on_put=on_put)) as (client, _store):
        with pytest.raises(WriteOutcomeUnknownError, match="update_profile") as caught:
            client.update_profile(weight_kg=71.4)
        _assert_clean_chain(caught)
        assert isinstance(caught.value.__cause__, ResponseError)
        assert "weight_kg" in str(caught.value.__cause__)


def test_failed_confirm_read_says_write_was_sent() -> None:
    state = _profile_body()
    puts: list[httpx.Request] = []
    reads: list[httpx.Request] = []

    def confirm() -> httpx.Response:
        return httpx.Response(500)

    with _client(_serve(state, puts=puts, reads=reads, confirm=confirm)) as (client, _store):
        with pytest.raises(WriteOutcomeUnknownError, match="update_profile") as caught:
            client.update_profile(height_cm=179.0)
        _assert_clean_chain(caught)
        assert isinstance(caught.value.__cause__, APIError)
        assert len(puts) == 1


def test_closed_client_does_not_update() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    with _client(handler) as (client, _store):
        client.close()
        with pytest.raises(TransportError, match="client is closed"):
            client.update_profile(ftp_watts=241.0)


def test_missing_token_does_not_update() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(500)

    with _client(handler, token=None) as (client, _store):
        with pytest.raises(AuthenticationError, match="token is missing"):
            client.update_profile(ftp_watts=241.0)
        assert calls["count"] == 0


def test_missing_whoosh_id_does_not_update() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(500)

    with _client(handler, whoosh_id=None) as (client, _store):
        with pytest.raises(AuthenticationError, match="whoosh_id"):
            client.update_profile(ftp_watts=241.0)
        assert calls["count"] == 0
