import json
import traceback
from collections.abc import Callable
from datetime import date, timedelta

import httpx
import pytest

from mywhoosh_api_client import (
    APIError,
    AuthenticationError,
    Client,
    Gender,
    Profile,
    ResponseError,
    Session,
)
from mywhoosh_api_client._login import LOGIN_PATH
from mywhoosh_api_client._profile import PROFILE_ACTION, PROFILE_PATH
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


def _profile_body(**overrides: object) -> dict[str, object]:
    profile: dict[str, object] = {
        "Weight": WEIGHT,
        "HeightCm": HEIGHT,
        "Gender": 0,
        "PlayerFirstName": FIRST_NAME,
        "PlayerLastName": LAST_NAME,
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
        "AlltimePowerpassport": {
            "Power6Second": 850.0,
            "Power30Second": 700.0,
            "Power3Minute": 400.0,
            "Power12Minute": 320.0,
        },
    }
    data = {
        "PlayerProfileStruct": profile,
        "PlayerPersonalStruct": personal,
    }
    payload: dict[str, object] = {"PlayerDataStruct": data}
    payload.update(overrides)
    return payload


def _login_body() -> dict[str, object]:
    return {
        "Success": True,
        "AccessToken": ACCESS,
        "WhooshId": WHOOSH_ID,
    }


def _assert_no_secrets(caught: pytest.ExceptionInfo[BaseException]) -> None:
    text = "".join(traceback.format_exception(caught.type, caught.value, caught.tb))
    for secret in (FIRST_NAME, LAST_NAME, "72.5", WHOOSH_ID, ACCESS, CALLER_VALUE):
        assert secret not in text


def test_get_profile_reads_confirmed_fields() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["host"] = request.url.host
        seen["path"] = request.url.path
        seen["authorization"] = request.headers.get("Authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_profile_body())

    client, http_client, _store = _client(handler)
    profile = client.get_profile()
    assert isinstance(profile, Profile)
    assert profile.weight_kg == WEIGHT
    assert profile.height_cm == HEIGHT
    assert profile.ftp_watts == FTP
    assert profile.max_power_watts == 800.0
    assert profile.max_heart_rate_bpm == 180.0
    assert profile.first_name == FIRST_NAME
    assert profile.last_name == LAST_NAME
    assert profile.birth_date == date(1990, 3, 2)
    assert profile.gender is Gender.MALE
    assert profile.level == 4
    assert profile.xp == 10
    assert profile.coins == 3
    assert profile.gems == 1
    assert profile.best_power.seconds_5 == 900.0
    assert profile.best_power.minutes_60 is None
    assert profile.power_passport.seconds_6 == 850.0
    assert profile.totals.distance_km == 12.5
    assert profile.totals.ride_time == timedelta(seconds=3600)
    assert profile.totals.elevation_m == 50.0
    assert profile.totals.calories_kcal == 400.0
    assert seen["method"] == "POST"
    assert seen["host"] == "services.mywhoosh.com"
    assert seen["path"] == PROFILE_PATH
    assert seen["authorization"] == f"Bearer {ACCESS}"
    body = seen["body"]
    assert isinstance(body, dict)
    assert body["Action"] == PROFILE_ACTION
    assert body["WhooshId"] == WHOOSH_ID
    assert body["DeviceId"] == DEVICE_ID
    assert body["Authorization"] == ""
    assert set(body) == {"WhooshId", "Action", "CorrelationId", "DeviceId", "Authorization"}
    text = repr(profile)
    assert text == "Profile()"
    assert repr(profile.best_power) == "BestPower()"
    assert repr(profile.power_passport) == "PowerPassport()"
    assert repr(profile.totals) == "ProfileTotals()"
    for hidden in (FIRST_NAME, LAST_NAME, "72.5", "178", "240", WHOOSH_ID):
        assert hidden not in text
        assert hidden not in repr(profile.best_power)
    client.close()
    http_client.close()


def test_missing_and_null_optional_fields_are_none() -> None:
    body = _profile_body()
    data = body["PlayerDataStruct"]
    assert isinstance(data, dict)
    profile = data["PlayerProfileStruct"]
    personal = data["PlayerPersonalStruct"]
    assert isinstance(profile, dict)
    assert isinstance(personal, dict)
    profile["Weight"] = None
    profile.pop("HeightCm")
    profile["PlayerFirstName"] = ""
    profile["Gender"] = None
    personal["FtpPlayer"] = 0
    personal["MaxHeartRate"] = 0
    personal["BestPower5Second"] = 0
    personal["DobDayId"] = 0
    personal["PlayerLevel"] = 0
    personal["TotalRideTime"] = 0
    personal["AlltimePowerpassport"] = None

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body)

    client, http_client, _store = _client(handler)
    result = client.get_profile()
    assert result.weight_kg is None
    assert result.height_cm is None
    assert result.first_name is None
    assert result.gender is None
    assert result.ftp_watts is None
    assert result.max_heart_rate_bpm is None
    assert result.best_power.seconds_5 is None
    assert result.birth_date is None
    assert result.level == 0
    assert result.totals.ride_time == timedelta(0)
    assert result.power_passport.seconds_6 is None
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda body: body.clear(), "PlayerDataStruct"),
        (
            lambda body: body.__setitem__("PlayerDataStruct", {"PlayerPersonalStruct": {}}),
            "PlayerProfileStruct",
        ),
        (
            lambda body: body.__setitem__("PlayerDataStruct", {"PlayerProfileStruct": {}}),
            "PlayerPersonalStruct",
        ),
    ],
)
def test_missing_structure_raises_response_error(
    mutate: Callable[[dict[str, object]], None],
    match: str,
) -> None:
    body = _profile_body()
    mutate(body)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body)

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match=match):
        client.get_profile()
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    ("path", "value", "match"),
    [
        (("PlayerProfileStruct", "Weight"), True, "weight_kg"),
        (("PlayerProfileStruct", "Weight"), "72.5", "weight_kg"),
        (("PlayerProfileStruct", "Weight"), float("nan"), "weight_kg"),
        (("PlayerProfileStruct", "HeightCm"), float("inf"), "height_cm"),
        (("PlayerPersonalStruct", "FtpPlayer"), -1, "ftp_watts"),
        (("PlayerPersonalStruct", "MaxPower"), False, "max_power_watts"),
        (("PlayerPersonalStruct", "MaxHeartRate"), "180", "max_heart_rate_bpm"),
        (("PlayerPersonalStruct", "BestPower5Second"), float("nan"), "best_power.seconds_5"),
        (("PlayerPersonalStruct", "PlayerLevel"), 1.5, "level"),
        (("PlayerPersonalStruct", "PlayerXP"), -1, "xp"),
        (("PlayerPersonalStruct", "Coins"), True, "coins"),
        (("PlayerPersonalStruct", "Gems"), "1", "gems"),
        (("PlayerPersonalStruct", "TotalRideTime"), float("inf"), "totals.ride_time"),
        (("PlayerPersonalStruct", "TotalElevation"), -5, "totals.elevation_m"),
        (("PlayerPersonalStruct", "TotalCaloriesBurn"), True, "totals.calories_kcal"),
        (("PlayerProfileStruct", "PlayerFirstName"), 1, "first_name"),
        (("PlayerProfileStruct", "Gender"), True, "gender"),
        (("PlayerProfileStruct", "Gender"), "0", "gender"),
        (("PlayerPersonalStruct", "DobDayId"), "2", "birth_date"),
    ],
)
def test_invalid_field_raises_response_error_without_values(
    path: tuple[str, str],
    value: object,
    match: str,
) -> None:
    body = _profile_body()
    data = body["PlayerDataStruct"]
    assert isinstance(data, dict)
    container = data[path[0]]
    assert isinstance(container, dict)
    container[path[1]] = value

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=json.dumps(body, allow_nan=True).encode())

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match=match) as caught:
        client.get_profile()
    text = "".join(traceback.format_exception(caught.type, caught.value, caught.tb))
    assert FIRST_NAME not in text
    assert "72.5" not in text
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    client.close()
    http_client.close()


def test_impossible_birth_date_raises_response_error() -> None:
    body = _profile_body()
    data = body["PlayerDataStruct"]
    assert isinstance(data, dict)
    personal = data["PlayerPersonalStruct"]
    assert isinstance(personal, dict)
    personal["DobDayId"] = 31
    personal["DobMonthId"] = 2

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body)

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="birth_date") as caught:
        client.get_profile()
    assert "31" not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (0, Gender.MALE),
        (1, Gender.FEMALE),
        (7, Gender.UNKNOWN),
        (None, None),
    ],
)
def test_gender_codes(code: object, expected: Gender | None) -> None:
    body = _profile_body()
    data = body["PlayerDataStruct"]
    assert isinstance(data, dict)
    profile = data["PlayerProfileStruct"]
    assert isinstance(profile, dict)
    if code is None:
        profile["Gender"] = None
    else:
        profile["Gender"] = code

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body)

    client, http_client, _store = _client(handler)
    assert client.get_profile().gender is expected
    client.close()
    http_client.close()


def test_missing_gender_is_none() -> None:
    body = _profile_body()
    data = body["PlayerDataStruct"]
    assert isinstance(data, dict)
    profile = data["PlayerProfileStruct"]
    assert isinstance(profile, dict)
    profile.pop("Gender")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body)

    client, http_client, _store = _client(handler)
    assert client.get_profile().gender is None
    client.close()
    http_client.close()


def test_missing_whoosh_id_does_not_send_a_request() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(500)

    client, http_client, _store = _client(handler, whoosh_id=None)
    with pytest.raises(AuthenticationError, match="whoosh_id") as caught:
        client.get_profile()
    assert "log in again" in str(caught.value)
    assert calls["count"] == 0
    client.close()
    http_client.close()


def test_http_401_without_reauth_raises_authentication_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401)

    client, http_client, _store = _client(handler)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client.get_profile()
    client.close()
    http_client.close()


def test_second_401_after_reauth_raises_authentication_error() -> None:
    calls = {"login": 0, "profile": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["profile"] += 1
        return httpx.Response(401)

    client, http_client, store = _client(
        handler, username=USERNAME, password=CALLER_VALUE, token=None
    )
    store.save(Session(device_id=DEVICE_ID))
    client.login(USERNAME, CALLER_VALUE)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client.get_profile()
    assert calls == {"login": 2, "profile": 2}
    client.close()
    http_client.close()


def test_http_426_without_reauth_raises_authentication_error() -> None:
    calls = {"profile": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["profile"] += 1
        return httpx.Response(426)

    client, http_client, _store = _client(handler)
    with pytest.raises(AuthenticationError, match="token was rejected") as caught:
        client.get_profile()
    assert isinstance(caught.value.__cause__, APIError)
    assert caught.value.__cause__.status_code == 426
    assert calls == {"profile": 1}
    _assert_no_secrets(caught)
    client.close()
    http_client.close()


def test_http_426_without_saved_credentials_raises_authentication_error() -> None:
    calls = {"login": 0, "profile": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["profile"] += 1
        return httpx.Response(426)

    client, http_client, _store = _client(handler)
    with pytest.raises(AuthenticationError, match="token was rejected") as caught:
        client.get_profile()
    assert isinstance(caught.value.__cause__, APIError)
    assert caught.value.__cause__.status_code == 426
    assert calls == {"login": 0, "profile": 1}
    client.close()
    http_client.close()


def test_http_426_with_reauth_logs_in_once_more() -> None:
    calls = {"login": 0, "profile": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["profile"] += 1
        if calls["profile"] == 1:
            return httpx.Response(426)
        return httpx.Response(200, json=_profile_body())

    client, http_client, store = _client(
        handler, username=USERNAME, password=CALLER_VALUE, token=None
    )
    store.save(Session(device_id=DEVICE_ID))
    client.login(USERNAME, CALLER_VALUE)
    profile = client.get_profile()
    assert profile.ftp_watts == FTP
    assert calls == {"login": 2, "profile": 2}
    client.close()
    http_client.close()


def test_second_426_after_reauth_keeps_api_error() -> None:
    calls = {"login": 0, "profile": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["profile"] += 1
        return httpx.Response(426)

    client, http_client, store = _client(
        handler, username=USERNAME, password=CALLER_VALUE, token=None
    )
    store.save(Session(device_id=DEVICE_ID))
    client.login(USERNAME, CALLER_VALUE)
    with pytest.raises(APIError, match="426") as caught:
        client.get_profile()
    assert caught.value.status_code == 426
    assert calls == {"login": 2, "profile": 2}
    _assert_no_secrets(caught)
    client.close()
    http_client.close()


def test_http_401_with_reauth_logs_in_once_more() -> None:
    calls = {"login": 0, "profile": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(200, json=_login_body())
        calls["profile"] += 1
        if calls["profile"] == 1:
            return httpx.Response(401)
        return httpx.Response(200, json=_profile_body())

    client, http_client, store = _client(
        handler, username=USERNAME, password=CALLER_VALUE, token=None
    )
    store.save(Session(device_id=DEVICE_ID))
    client.login(USERNAME, CALLER_VALUE)
    profile = client.get_profile()
    assert profile.ftp_watts == FTP
    assert calls == {"login": 2, "profile": 2}
    client.close()
    http_client.close()


def test_invalid_passport_type_raises_response_error() -> None:
    body = _profile_body()
    data = body["PlayerDataStruct"]
    assert isinstance(data, dict)
    personal = data["PlayerPersonalStruct"]
    assert isinstance(personal, dict)
    personal["AlltimePowerpassport"] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body)

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="power_passport") as caught:
        client.get_profile()
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    client.close()
    http_client.close()


@pytest.mark.parametrize("field", ["DobDayId", "DobMonthId", "DobYearId"])
@pytest.mark.parametrize("value", [10**12, 10**30])
def test_huge_birth_date_part_raises_response_error(field: str, value: int) -> None:
    body = _profile_body()
    data = body["PlayerDataStruct"]
    assert isinstance(data, dict)
    personal = data["PlayerPersonalStruct"]
    assert isinstance(personal, dict)
    personal[field] = value

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body)

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="birth_date") as caught:
        client.get_profile()
    assert str(value) not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    client.close()
    http_client.close()


def test_missing_birth_date_part_is_none() -> None:
    body = _profile_body()
    data = body["PlayerDataStruct"]
    assert isinstance(data, dict)
    personal = data["PlayerPersonalStruct"]
    assert isinstance(personal, dict)
    personal.pop("DobMonthId")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body)

    client, http_client, _store = _client(handler)
    assert client.get_profile().birth_date is None
    client.close()
    http_client.close()


def test_http_401_without_reauth_keeps_cause_status() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401)

    client, http_client, _store = _client(handler)
    with pytest.raises(AuthenticationError, match="token was rejected") as caught:
        client.get_profile()
    assert isinstance(caught.value.__cause__, APIError)
    assert caught.value.__cause__.status_code == 401
    client.close()
    http_client.close()


def test_non_json_profile_raises_response_error_without_values() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not-json-secret")

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="not JSON") as caught:
        client.get_profile()
    assert "not-json-secret" not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    client.close()
    http_client.close()
