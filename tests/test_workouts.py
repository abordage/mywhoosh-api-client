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
    reauth_on_401: bool = False,
    token: str | None = ACCESS,
) -> tuple[Client, httpx.Client, MemorySessionStore]:
    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=token, whoosh_id=WHOOSH_ID))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client,
        session_store=store,
        reauth_on_401=reauth_on_401,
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
            workout_id=WORKOUT_ID,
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
    assert workouts[0].workout_id == "7"
    assert workouts[0].description is None
    assert workouts[0].tss is None
    assert workouts[0].category == "Tempo"
    client.close()
    http_client.close()


def test_repr_omits_private_workout_fields() -> None:
    workout = Workout(
        workout_id=WORKOUT_ID,
        title=TITLE,
        description=DESCRIPTION,
        duration=timedelta(seconds=60),
        tss=10,
        category="Tempo",
    )
    text = repr(workout)
    assert WORKOUT_ID not in text
    assert TITLE not in text
    assert DESCRIPTION not in text
    assert "10" not in text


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
        _zip_bytes([("Workouts/Categories/Tempo/b.json", _record())]),
        _zip_bytes([("Workouts/Categories/Tempo_Category_11/b.json", _record(tss=-1))]),
        _zip_bytes([("Workouts/Categories/Tempo_Category_11/b.json", _record(tss="x"))]),
    ],
)
def test_invalid_catalog_archive_raises_response_error(archive: bytes) -> None:
    with pytest.raises(ResponseError):
        parse_workout_catalog(archive)


def test_missing_zip_url_raises_response_error() -> None:
    client, http_client, _store = _client(_handler(library={"SecretForeignKey": "nope"}))
    with pytest.raises(ResponseError, match="MyWhooshWorkoutsZipURL"):
        client.list_workouts()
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
    client = Client(http_client=http_client, session_store=store, reauth_on_401=True)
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
