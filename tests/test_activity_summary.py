import json
import traceback
from collections.abc import Callable

import httpx
import pytest

from mywhoosh_api_client import (
    Activity,
    ActivitySummary,
    AuthenticationError,
    Client,
    RequestRefusedError,
    ResponseError,
    Session,
)
from mywhoosh_api_client._activities import SUMMARY_PATH
from mywhoosh_api_client._login import LOGIN_PATH
from mywhoosh_api_client._session import MemorySessionStore, SessionStore

USERNAME = "rider@example.test"
CALLER_VALUE = "secret-password"
ACCESS = "secret-token"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"
FILE_ID = "file-secret"
METRIC = 187.5


def _activity(**overrides: object) -> Activity:
    payload: dict[str, object] = {"id": "activity-1", "activityFileId": FILE_ID}
    payload.update(overrides)
    return Activity.model_validate(payload)


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    store: SessionStore | None = None,
    username: str | None = None,
    password: str | None = None,
    token: str | None = ACCESS,
) -> tuple[Client, httpx.Client, SessionStore]:
    session_store = store if store is not None else MemorySessionStore()
    if store is None:
        session_store.save(Session(device_id=DEVICE_ID, access_token=token))
    owned = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=owned,
        session_store=session_store,
        username=username,
        password=password,
    )
    return client, owned, session_store


def _summary_data(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "normalizePower": 210,
        "totalWorkout": 640,
        "traningLoad": 78.4,
        "intensity": 82,
        "wattPerKg": 2.6,
        "elevation": 0.12,
        "watt": 180,
    }
    payload.update(overrides)
    return payload


def _summary_body(data: object | None = None, **overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "error": False,
        "code": 200,
        "message": None,
        "display": False,
        "data": _summary_data() if data is None else data,
    }
    payload.update(overrides)
    return payload


def _ok_handler(
    seen: dict[str, object] | None = None,
    *,
    body: dict[str, object] | None = None,
) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen["path"] = request.url.path
            seen["host"] = request.url.host
            seen["auth"] = request.headers.get("Authorization")
            seen["body"] = json.loads(request.content)
        payload = _summary_body() if body is None else body
        return httpx.Response(200, content=json.dumps(payload, allow_nan=True).encode())

    return handler


def _assert_safe(error: BaseException) -> None:
    text = "".join(traceback.format_exception(error))
    assert FILE_ID not in text
    assert str(METRIC) not in text
    assert ACCESS not in text


def test_get_activity_summary_reads_all_fields() -> None:
    seen: dict[str, object] = {}
    client, http_client, _store = _client(_ok_handler(seen))
    summary = client.get_activity_summary(_activity())
    assert summary == ActivitySummary(
        activity_file_id=FILE_ID,
        normalized_power_watts=210.0,
        work_kj=640.0,
        tss=78.4,
        intensity_factor=0.82,
        average_watts_per_kg=2.6,
    )
    assert seen["path"] == SUMMARY_PATH
    assert seen["host"] == "service14.mywhoosh.com"
    assert seen["auth"] == f"Bearer {ACCESS}"
    assert seen["body"] == {"fileId": FILE_ID}
    assert repr(summary) == "ActivitySummary()"
    assert "210" not in repr(summary)
    client.close()
    http_client.close()


def test_get_activity_summary_accepts_activity_file_id() -> None:
    seen: dict[str, object] = {}
    client, http_client, _store = _client(_ok_handler(seen))
    summary = client.get_activity_summary(FILE_ID)
    assert summary.activity_file_id == FILE_ID
    assert summary.normalized_power_watts == 210.0
    assert seen["body"] == {"fileId": FILE_ID}
    assert FILE_ID not in repr(summary)
    client.close()
    http_client.close()


def test_get_activity_summary_does_not_require_whoosh_id() -> None:
    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS))
    client, http_client, _store = _client(_ok_handler(), store=store)
    summary = client.get_activity_summary(_activity())
    assert summary.work_kj == 640.0
    client.close()
    http_client.close()


def test_get_activity_summary_keeps_missing_and_null_as_none() -> None:
    client, http_client, _store = _client(
        _ok_handler(
            body=_summary_body({"normalizePower": 210, "traningLoad": None, "wattPerKg": None})
        )
    )
    summary = client.get_activity_summary(_activity())
    assert summary.normalized_power_watts == 210.0
    assert summary.work_kj is None
    assert summary.tss is None
    assert summary.intensity_factor is None
    assert summary.average_watts_per_kg is None
    client.close()
    http_client.close()


def test_get_activity_summary_keeps_zero() -> None:
    client, http_client, _store = _client(
        _ok_handler(
            body=_summary_body(
                {
                    "normalizePower": 0,
                    "totalWorkout": 0,
                    "traningLoad": 0,
                    "intensity": 0,
                    "wattPerKg": 0,
                }
            )
        )
    )
    summary = client.get_activity_summary(_activity())
    assert summary.normalized_power_watts == 0.0
    assert summary.work_kj == 0.0
    assert summary.tss == 0.0
    assert summary.intensity_factor == 0.0
    assert summary.average_watts_per_kg == 0.0
    client.close()
    http_client.close()


def test_missing_file_id_does_not_send_a_request() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(500)

    client, http_client, _store = _client(handler)
    with pytest.raises(ValueError, match="activity_file_id"):
        client.get_activity_summary(_activity(activityFileId=""))
    with pytest.raises(ValueError, match="activity_file_id"):
        client.get_activity_summary(_activity(activityFileId=None))
    with pytest.raises(ValueError, match="activity_file_id"):
        client.get_activity_summary("")
    with pytest.raises(ValueError, match="Activity or activity_file_id"):
        client.get_activity_summary(1)  # type: ignore[arg-type]
    assert calls["count"] == 0
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    ("field", "value", "public"),
    [
        ("normalizePower", "210", "normalized_power_watts"),
        ("totalWorkout", True, "work_kj"),
        ("traningLoad", -1, "tss"),
        ("intensity", float("inf"), "intensity_factor"),
        ("wattPerKg", float("nan"), "average_watts_per_kg"),
    ],
)
def test_invalid_summary_field_raises_without_the_value(
    field: str, value: object, public: str
) -> None:
    data = _summary_data(normalizePower=METRIC)
    data[field] = value
    client, http_client, _store = _client(_ok_handler(body=_summary_body(data)))
    with pytest.raises(ResponseError) as caught:
        client.get_activity_summary(_activity())
    assert str(caught.value) == f"activity summary response is incomplete: {public}"
    _assert_safe(caught.value)
    client.close()
    http_client.close()


def test_summary_data_that_is_not_an_object_raises() -> None:
    client, http_client, _store = _client(_ok_handler(body=_summary_body(["nope"])))
    with pytest.raises(ResponseError, match="data:dict_type"):
        client.get_activity_summary(_activity())
    client.close()
    http_client.close()


def test_summary_without_any_of_the_five_fields_raises() -> None:
    client, http_client, _store = _client(
        _ok_handler(body=_summary_body({"elevation": 0.12, "watt": 180}))
    )
    with pytest.raises(ResponseError, match="activity summary response is incomplete: data"):
        client.get_activity_summary(_activity())
    client.close()
    http_client.close()


def test_summary_body_error_at_http_200_raises() -> None:
    client, http_client, _store = _client(
        _ok_handler(body=_summary_body(error=True, code=400, data={"normalizePower": METRIC}))
    )
    with pytest.raises(
        RequestRefusedError, match="activity summary response failed with code 400"
    ) as caught:
        client.get_activity_summary(_activity())
    _assert_safe(caught.value)
    client.close()
    http_client.close()


def test_summary_401_logs_in_again_when_reauth_is_on() -> None:
    calls = {"login": 0, "summary": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(
                200,
                json={"Success": True, "AccessToken": ACCESS, "WhooshId": "whoosh-secret"},
            )
        if request.url.path == SUMMARY_PATH:
            calls["summary"] += 1
            if calls["summary"] == 1:
                return httpx.Response(401)
            return httpx.Response(200, json=_summary_body())
        return httpx.Response(500)

    client, http_client, store = _client(
        handler, username=USERNAME, password=CALLER_VALUE, token=None
    )
    store.save(Session(device_id=DEVICE_ID))
    client.login(USERNAME, CALLER_VALUE)
    summary = client.get_activity_summary(_activity())
    assert summary.tss == 78.4
    assert calls == {"login": 2, "summary": 2}
    client.close()
    http_client.close()


def test_summary_body_401_without_reauth_is_rejected() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_summary_body(code=401))

    client, http_client, _store = _client(handler)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client.get_activity_summary(_activity())
    client.close()
    http_client.close()
