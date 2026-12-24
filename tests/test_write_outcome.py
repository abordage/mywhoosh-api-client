import traceback
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from mywhoosh_api_client import (
    APIError,
    AuthenticationError,
    Client,
    RateLimitError,
    RequestRefusedError,
    ResponseError,
    Session,
    TransportError,
    Workout,
    WorkoutStep,
    WriteOutcomeUnknownError,
)
from mywhoosh_api_client._activities import ACTIVITIES_PATH
from mywhoosh_api_client._calendar import CALENDAR_CREATE_PATH
from mywhoosh_api_client._custom import CUSTOM_PATH
from mywhoosh_api_client._custom_write import CUSTOM_WRITE_PATH, custom_delete_path
from mywhoosh_api_client._favorites import FAVORITE_PATH, FAVORITE_UPLOAD_PATH
from mywhoosh_api_client._login import LOGIN_PATH
from mywhoosh_api_client._profile import PROFILE_PATH
from mywhoosh_api_client._session import MemorySessionStore

USERNAME = "rider@example.test"
CALLER_VALUE = "secret-password"
ACCESS = "secret-token"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"
WHOOSH_ID = "whoosh-secret"
WORKOUT_ID = "42"
ENTRY_ID = "calendar-secret-id"
START = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)

WRITE_METHODS = (
    "schedule_workout",
    "delete_calendar_entry",
    "update_profile",
    "add_favorite_workout",
    "remove_favorite_workout",
    "create_custom_workout",
    "update_custom_workout",
    "delete_custom_workout",
)


def _workout() -> Workout:
    return Workout(
        id=WORKOUT_ID,
        title="Secret catalog title",
        duration=timedelta(hours=1),
        category="Endurance",
    )


def _steps() -> tuple[WorkoutStep, ...]:
    return (WorkoutStep.steady(timedelta(seconds=60), power=0.8),)


def _custom_record() -> dict[str, object]:
    return {
        "Id": 42,
        "Name": "Secret custom title",
        "Description": "",
        "Time": 60,
        "TSS": 12,
        "IF": 0.7,
        "WorkoutStepsArray": [
            {
                "Id": 1,
                "StepType": "E_Normal",
                "Time": 60,
                "Power": 0.8,
                "StartPower": 0,
                "EndPower": 0,
                "Rpm": 0,
                "WorkoutMessage": [],
            }
        ],
    }


def _profile_body() -> dict[str, object]:
    return {
        "PlayerDataStruct": {
            "PlayerProfileStruct": {"Weight": 72.5, "HeightCm": 178.0},
            "PlayerPersonalStruct": {"FtpPlayer": 240.0},
        },
        "PlayerGameData": {},
    }


def _calendar_ok() -> dict[str, object]:
    return {
        "status": True,
        "code": 200,
        "data": {
            "TaskId": ENTRY_ID,
            "TaskType": "E_Simple_Workout",
            "TaskTypeId": WORKOUT_ID,
            "TaskName": "Secret workout title",
            "TaskStartedTimeEpoc": int(START.timestamp()),
            "TaskEndEpochTime": int(START.timestamp()) + 3600,
            "TaskState": "E_NotStarted",
            "SportMode": "E_Cycling",
        },
    }


class _Account:
    def __init__(self) -> None:
        self.write_error: Exception | None = None
        self.write_status = 200
        self.write_body: object = None
        self.read_error: Exception | None = None
        self.confirm_error: Exception | None = None
        self.confirm_unauthorized = False
        self.confirm_items: list[dict[str, object]] | None = None
        self.reject_write_once = False
        self.writes = 0
        self.reads = 0
        self.favorite_reads = 0
        self.profile_reads = 0
        self.wrote = False
        self.custom_deleted = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == LOGIN_PATH:
            return httpx.Response(
                200,
                json={"Success": True, "AccessToken": "fresh-token", "WhooshId": WHOOSH_ID},
            )
        if path == PROFILE_PATH and request.method == "POST":
            self.profile_reads += 1
            if self.wrote and self.confirm_error is not None:
                raise self.confirm_error
            if not self.wrote and self.read_error is not None:
                raise self.read_error
            return httpx.Response(200, json=_profile_body())
        if path == PROFILE_PATH and request.method == "PUT":
            return self._write(httpx.Response(200, content=b""))
        if path == FAVORITE_PATH:
            self.favorite_reads += 1
            if self.wrote and self.confirm_unauthorized:
                return httpx.Response(401)
            if self.wrote and self.confirm_error is not None:
                raise self.confirm_error
            if not self.wrote and self.read_error is not None:
                raise self.read_error
            items: list[dict[str, object]]
            if self.wrote and self.confirm_items is not None:
                items = self.confirm_items
            elif self.wrote:
                items = [
                    {"workoutName": "Secret favorite title", "workoutId": 7, "type": "E_Cycling"},
                    {
                        "workoutName": "Secret catalog title",
                        "workoutId": 42,
                        "type": "E_Cycling",
                    },
                ]
            else:
                items = [
                    {"workoutName": "Secret favorite title", "workoutId": 7, "type": "E_Cycling"}
                ]
            return httpx.Response(
                200,
                json={"status": True, "data": {"listOfFavouriteWorkouts": items}},
            )
        if path == FAVORITE_UPLOAD_PATH:
            return self._write(httpx.Response(200, json={"status": True, "data": {}}))
        if path == CUSTOM_PATH:
            self.reads += 1
            if self.custom_deleted and self.confirm_unauthorized:
                return httpx.Response(401)
            if self.custom_deleted and self.confirm_error is not None:
                raise self.confirm_error
            if self.read_error is not None:
                raise self.read_error
            if self.custom_deleted:
                return httpx.Response(200, json={"status": True, "data": []})
            item = dict(_custom_record())
            item["WorkoutId"] = item.pop("Id")
            return httpx.Response(200, json={"status": True, "data": [item]})
        if path == CUSTOM_WRITE_PATH and request.method == "POST":
            return self._write(
                httpx.Response(201, json={"status": True, "message": "ok", "display": False})
            )
        if path == custom_delete_path(WORKOUT_ID):
            response = self._write(
                httpx.Response(200, json={"status": True, "message": "ok", "display": False})
            )
            if response.status_code == 200 and self.write_body is None:
                self.custom_deleted = True
            return response
        if path == CALENDAR_CREATE_PATH:
            return self._write(httpx.Response(200, json=_calendar_ok()))
        if path.startswith("/v1/task/") and request.method == "DELETE":
            return self._write(httpx.Response(200, json={"status": True, "code": 200, "data": {}}))
        if path == ACTIVITIES_PATH:
            raise AssertionError("unexpected activities request")
        raise AssertionError(f"unexpected {request.method} {path}")

    def _write(self, success: httpx.Response) -> httpx.Response:
        self.writes += 1
        if self.reject_write_once:
            self.reject_write_once = False
            return httpx.Response(401)
        if self.write_error is not None:
            raise self.write_error
        if self.write_status != 200:
            self.wrote = True
            return httpx.Response(self.write_status)
        if self.write_body is not None:
            self.wrote = True
            if isinstance(self.write_body, bytes):
                return httpx.Response(200, content=self.write_body)
            return httpx.Response(200, json=self.write_body)
        self.wrote = True
        return success


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    username: str | None = None,
    password: str | None = None,
) -> tuple[Client, httpx.Client]:
    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS, whoosh_id=WHOOSH_ID))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client,
        session_store=store,
        username=username,
        password=password,
    )
    return client, http_client


def _call(client: Client, method: str) -> None:
    if method == "schedule_workout":
        client.schedule_workout(_workout(), START)
        return
    if method == "delete_calendar_entry":
        client.delete_calendar_entry(ENTRY_ID)
        return
    if method == "update_profile":
        client.update_profile(ftp_watts=250.0)
        return
    if method == "add_favorite_workout":
        client.add_favorite_workout(_workout())
        return
    if method == "remove_favorite_workout":
        client.remove_favorite_workout("7")
        return
    if method == "create_custom_workout":
        client.create_custom_workout(title="Secret custom title", steps=_steps())
        return
    if method == "update_custom_workout":
        client.update_custom_workout(WORKOUT_ID, title="Secret updated title")
        return
    if method == "delete_custom_workout":
        client.delete_custom_workout(WORKOUT_ID)
        return
    raise AssertionError(method)


def _assert_no_httpx_or_token(exc: BaseException) -> None:
    text = "".join(traceback.format_exception(exc))
    assert ACCESS not in text
    assert CALLER_VALUE not in text
    pending = [exc]
    seen: set[int] = set()
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        assert not isinstance(current, httpx.HTTPError)
        assert not type(current).__module__.startswith("httpx")
        if current.__cause__ is not None:
            pending.append(current.__cause__)
        if current.__context__ is not None:
            pending.append(current.__context__)


@pytest.mark.parametrize("method", WRITE_METHODS)
@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("down"),
        httpx.ConnectTimeout("slow"),
        httpx.PoolTimeout("pool"),
        httpx.ProxyError("proxy"),
    ],
)
def test_write_not_sent_is_transport_error(method: str, error: Exception) -> None:
    account = _Account()
    account.write_error = error
    client, http_client = _client(account.handler)
    with pytest.raises(TransportError):
        _call(client, method)
    assert account.writes == 1
    client.close()
    http_client.close()


@pytest.mark.parametrize("method", WRITE_METHODS)
def test_closed_client_write_is_transport_error(method: str) -> None:
    account = _Account()
    client, http_client = _client(account.handler)
    client.close()
    with pytest.raises(TransportError, match="closed"):
        _call(client, method)
    http_client.close()


@pytest.mark.parametrize("method", WRITE_METHODS)
@pytest.mark.parametrize(
    "error",
    [
        httpx.ReadTimeout("slow"),
        httpx.WriteTimeout("slow"),
        httpx.ReadError("drop"),
        httpx.WriteError("drop"),
        httpx.RemoteProtocolError("drop"),
        httpx.DecodingError("broken"),
    ],
)
def test_write_httpx_failure_after_send_is_unknown(method: str, error: Exception) -> None:
    account = _Account()
    account.write_error = error
    client, http_client = _client(account.handler)
    with pytest.raises(WriteOutcomeUnknownError, match=method) as caught:
        _call(client, method)
    assert isinstance(caught.value.__cause__, TransportError)
    _assert_no_httpx_or_token(caught.value)
    client.close()
    http_client.close()


@pytest.mark.parametrize("method", WRITE_METHODS)
@pytest.mark.parametrize("status", [500, 503])
def test_write_5xx_is_unknown(method: str, status: int) -> None:
    account = _Account()
    account.write_status = status
    client, http_client = _client(account.handler)
    with pytest.raises(WriteOutcomeUnknownError, match=method) as caught:
        _call(client, method)
    assert isinstance(caught.value.__cause__, APIError)
    assert caught.value.__cause__.status_code == status
    _assert_no_httpx_or_token(caught.value)
    client.close()
    http_client.close()


@pytest.mark.parametrize("method", WRITE_METHODS)
def test_write_429_is_rate_limit(method: str) -> None:
    account = _Account()
    account.write_status = 429
    client, http_client = _client(account.handler)
    with pytest.raises(RateLimitError):
        _call(client, method)
    client.close()
    http_client.close()


@pytest.mark.parametrize("method", WRITE_METHODS)
@pytest.mark.parametrize("status", [302, 400, 404])
def test_write_other_http_error_is_api_error(method: str, status: int) -> None:
    account = _Account()
    account.write_status = status
    client, http_client = _client(account.handler)
    with pytest.raises(APIError) as caught:
        _call(client, method)
    assert caught.value.status_code == status
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "method",
    [
        "schedule_workout",
        "delete_calendar_entry",
        "add_favorite_workout",
        "remove_favorite_workout",
        "create_custom_workout",
        "update_custom_workout",
        "delete_custom_workout",
    ],
)
@pytest.mark.parametrize("code", [400, 404, 422])
def test_write_body_4xx_is_request_refused_error(method: str, code: int) -> None:
    account = _Account()
    account.write_body = {"status": False, "code": code}
    client, http_client = _client(account.handler)
    with pytest.raises(RequestRefusedError, match=f"code {code}") as caught:
        _call(client, method)
    assert caught.value.code == code
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "method",
    [
        "schedule_workout",
        "delete_calendar_entry",
        "create_custom_workout",
        "update_custom_workout",
    ],
)
@pytest.mark.parametrize(
    "body",
    [
        {"error": True},
        {"error": True, "code": 200},
    ],
)
def test_write_error_true_is_unknown(method: str, body: dict[str, object]) -> None:
    account = _Account()
    account.write_body = body
    client, http_client = _client(account.handler)
    with pytest.raises(WriteOutcomeUnknownError, match=method) as caught:
        _call(client, method)
    assert isinstance(caught.value.__cause__, RequestRefusedError)
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "method",
    [
        "schedule_workout",
        "delete_calendar_entry",
        "add_favorite_workout",
        "remove_favorite_workout",
        "create_custom_workout",
        "update_custom_workout",
        "delete_custom_workout",
    ],
)
@pytest.mark.parametrize(
    "body",
    [
        b"not-json",
        {"status": False},
        {"status": False, "code": 200},
        {"status": False, "code": 500},
    ],
)
def test_write_unparsed_or_other_body_failure_is_unknown(method: str, body: object) -> None:
    account = _Account()
    account.write_body = body
    client, http_client = _client(account.handler)
    with pytest.raises(WriteOutcomeUnknownError, match=method) as caught:
        _call(client, method)
    if body == b"not-json":
        assert isinstance(caught.value.__cause__, ResponseError)
    else:
        assert isinstance(caught.value.__cause__, RequestRefusedError)
    _assert_no_httpx_or_token(caught.value)
    client.close()
    http_client.close()


def test_profile_write_ignores_response_body() -> None:
    account = _Account()
    account.write_body = b"not-json"
    client, http_client = _client(account.handler)
    profile = client.update_profile(ftp_watts=240.0)
    assert profile.ftp_watts == 240.0
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "method",
    [
        "update_profile",
        "add_favorite_workout",
        "remove_favorite_workout",
        "create_custom_workout",
        "update_custom_workout",
    ],
)
def test_read_error_before_write_keeps_its_type(method: str) -> None:
    account = _Account()
    account.read_error = httpx.ConnectError("down")
    client, http_client = _client(account.handler)
    with pytest.raises(TransportError):
        _call(client, method)
    assert account.writes == 0
    client.close()
    http_client.close()


def test_write_401_then_503_is_unknown() -> None:
    account = _Account()
    account.reject_write_once = True
    account.write_status = 503
    client, http_client = _client(account.handler, username=USERNAME, password=CALLER_VALUE)
    client.login(USERNAME, CALLER_VALUE)
    with pytest.raises(WriteOutcomeUnknownError, match="schedule_workout") as caught:
        client.schedule_workout(_workout(), START)
    assert isinstance(caught.value.__cause__, APIError)
    assert caught.value.__cause__.status_code == 503
    assert account.writes == 2
    _assert_no_httpx_or_token(caught.value)
    client.close()
    http_client.close()


def test_favorite_confirm_drop_is_unknown() -> None:
    account = _Account()
    account.confirm_error = httpx.ConnectError("down")
    client, http_client = _client(account.handler)
    with pytest.raises(WriteOutcomeUnknownError, match="add_favorite_workout") as caught:
        client.add_favorite_workout(_workout())
    assert isinstance(caught.value.__cause__, TransportError)
    client.close()
    http_client.close()


def test_favorite_confirm_401_failed_login_is_unknown() -> None:
    account = _Account()
    account.confirm_unauthorized = True

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH and account.wrote:
            return httpx.Response(401)
        return account.handler(request)

    client, http_client = _client(handler, username=USERNAME, password=CALLER_VALUE)
    client.login(USERNAME, CALLER_VALUE)
    with pytest.raises(WriteOutcomeUnknownError, match="add_favorite_workout") as caught:
        client.add_favorite_workout(_workout())
    assert isinstance(caught.value.__cause__, AuthenticationError)
    _assert_no_httpx_or_token(caught.value)
    client.close()
    http_client.close()


def test_favorite_confirm_other_list_is_unknown() -> None:
    account = _Account()
    account.confirm_items = [
        {"workoutName": "Secret favorite title", "workoutId": 7, "type": "E_Cycling"}
    ]
    client, http_client = _client(account.handler)
    with pytest.raises(WriteOutcomeUnknownError, match="add_favorite_workout") as caught:
        client.add_favorite_workout(_workout())
    assert isinstance(caught.value.__cause__, ResponseError)
    client.close()
    http_client.close()
