import io
import json
import logging
import os
import zipfile
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from mywhoosh_api_client import (
    Client,
    FileCache,
    RequestRefusedError,
    ResponseError,
    Session,
)
from mywhoosh_api_client._achievements import CHALLENGES_PATH, PROGRESS_PATH
from mywhoosh_api_client._activities import DOWNLOAD_PATH, SUMMARY_PATH
from mywhoosh_api_client._cache import (
    ACHIEVEMENTS_CACHE_KEY,
    ROUTES_CACHE_KEY,
    WORKOUTS_CACHE_KEY,
    cache_filename,
    fit_cache_key,
    summary_cache_key,
)
from mywhoosh_api_client._routes import ROUTES_PATH
from mywhoosh_api_client._session import MemorySessionStore
from mywhoosh_api_client._workouts import LIBRARY_PATH

posix_only = pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
ACCESS = "secret-token"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"
WHOOSH_ID = "whoosh-secret"
FILE_ID = "file-secret"
FILE_URL = "https://files.example.com/activity.fit"
ZIP_URL = "https://cdn.example.test/catalog.zip"
TRAVERSAL_ID = "../../x"


def _fit_bytes() -> bytes:
    data = b"ride"
    header = bytearray(14)
    header[0] = 14
    header[4:8] = len(data).to_bytes(4, "little")
    header[8:12] = b".FIT"
    return bytes(header) + data + b"\x00\x00"


FIT = _fit_bytes()


class MemoryCache:
    def __init__(self) -> None:
        self.entries: dict[str, bytes] = {}
        self.saved: list[str] = []

    def load(self, key: str, *, max_age: timedelta | None) -> bytes | None:
        del max_age
        return self.entries.get(key)

    def save(self, key: str, content: bytes) -> None:
        self.saved.append(key)
        self.entries[key] = content


class FailingCache:
    def load(self, key: str, *, max_age: timedelta | None) -> bytes | None:
        del key, max_age
        raise OSError("cache path secret")

    def save(self, key: str, content: bytes) -> None:
        del key, content
        raise OSError("cache path secret")


def _store(*, token: str | None = ACCESS, whoosh_id: str | None = WHOOSH_ID) -> MemorySessionStore:
    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=token, whoosh_id=whoosh_id))
    return store


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    cache: MemoryCache | FileCache | FailingCache | None = None,
    store: MemorySessionStore | None = None,
    catalog_max_age: timedelta = timedelta(days=1),
) -> tuple[Client, httpx.Client]:
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client,
        session_store=_store() if store is None else store,
        cache=cache,
        catalog_max_age=catalog_max_age,
    )
    return client, http_client


def _summary_body(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "normalizePower": 210,
        "totalWorkout": 640,
        "traningLoad": 78.4,
        "intensity": 82,
        "wattPerKg": 2.6,
    }
    data.update(overrides)
    return {"error": False, "code": 200, "data": data}


def _zip_bytes() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "Workouts/Categories/Tempo_Category_1/a.json",
            json.dumps({"Id": 42, "Name": "Tempo ride", "Time": 1800, "TSS": 32.5}),
        )
    return buffer.getvalue()


def _routes_body() -> list[object]:
    return [
        {
            "WorldName": "World",
            "Routes": [
                {
                    "Id": 17,
                    "Name": "Loop",
                    "Km": 12,
                    "Elevation": 80,
                    "Difficulty": 0,
                    "RouteType": "E_Circuit",
                    "bIsAvailableForFreeRide": True,
                }
            ],
        }
    ]


def _achievement_handler(seen: list[str]) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path == CHALLENGES_PATH:
            return httpx.Response(
                200,
                json={
                    "TotalAchievements": {
                        "General": [
                            {
                                "id": "ach-1",
                                "name": "First",
                                "categoryId": "General",
                                "amount": 10,
                            }
                        ]
                    }
                },
            )
        if request.url.path == PROGRESS_PATH:
            return httpx.Response(
                200,
                json={
                    "achievementProgressArr": [
                        {
                            "achievementId": "ach-1",
                            "achievementProgress": 4,
                            "isComplete": False,
                        }
                    ]
                },
            )
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    return handler


def test_summary_hit_sends_no_request_and_needs_no_token() -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if request.url.path == SUMMARY_PATH:
            return httpx.Response(200, json=_summary_body())
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    cache = MemoryCache()
    client, http_client = _client(handler, cache=cache)
    first = client.get_activity_summary(FILE_ID)
    client.close()
    http_client.close()

    empty = MemorySessionStore()
    empty.save(Session(device_id=DEVICE_ID))
    client, http_client = _client(handler, cache=cache, store=empty)
    second = client.get_activity_summary(FILE_ID)
    assert second == first
    assert calls["count"] == 1
    client.close()
    http_client.close()


def test_fit_hit_sends_no_request_and_needs_no_token() -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json={"error": False, "code": 200, "data": FILE_URL})
        if str(request.url) == FILE_URL:
            return httpx.Response(200, content=FIT)
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    cache = MemoryCache()
    client, http_client = _client(handler, cache=cache)
    assert client.download_fit(FILE_ID) == FIT
    client.close()
    http_client.close()

    empty = MemorySessionStore()
    empty.save(Session(device_id=DEVICE_ID))
    client, http_client = _client(handler, cache=cache, store=empty)
    assert client.download_fit(FILE_ID) == FIT
    assert calls["count"] == 2
    client.close()
    http_client.close()


def test_catalog_hit_sends_no_request() -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if request.url.path == LIBRARY_PATH:
            return httpx.Response(200, json={"MyWhooshWorkoutsZipURL": ZIP_URL})
        if str(request.url) == ZIP_URL:
            return httpx.Response(200, content=_zip_bytes())
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    cache = MemoryCache()
    client, http_client = _client(handler, cache=cache)
    first = client.list_workouts()
    second = client.list_workouts()
    assert second == first
    assert calls["count"] == 2
    client.close()
    http_client.close()


def test_file_cache_expired_catalog_is_requested_again(tmp_path: Path) -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if request.url.path == ROUTES_PATH:
            return httpx.Response(200, json=_routes_body())
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    cache = FileCache(tmp_path / "cache")
    client, http_client = _client(handler, cache=cache, catalog_max_age=timedelta(days=1))
    client.list_routes()
    entry = tmp_path / "cache" / cache_filename("routes")
    os.utime(entry, (1, 1))
    client.list_routes()
    assert calls["count"] == 2
    client.close()
    http_client.close()


def test_damaged_cache_entry_is_requested_again(tmp_path: Path) -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if request.url.path == SUMMARY_PATH:
            return httpx.Response(200, json=_summary_body())
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    folder = tmp_path / "cache"
    cache = FileCache(folder)
    client, http_client = _client(handler, cache=cache)
    client.get_activity_summary(FILE_ID)
    entry = folder / cache_filename(summary_cache_key(FILE_ID))
    entry.write_bytes(b"not-json")
    if os.name != "nt":
        entry.chmod(0o600)
    summary = client.get_activity_summary(FILE_ID)
    assert summary.tss == 78.4
    assert calls["count"] == 2
    assert json.loads(entry.read_bytes())["data"]["traningLoad"] == 78.4
    client.close()
    http_client.close()


def test_incomplete_summary_is_not_saved() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == SUMMARY_PATH:
            return httpx.Response(200, json=_summary_body(wattPerKg=None))
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    cache = MemoryCache()
    client, http_client = _client(handler, cache=cache)
    summary = client.get_activity_summary(FILE_ID)
    assert summary.average_watts_per_kg is None
    assert cache.entries == {}
    client.close()
    http_client.close()


def test_refused_response_is_not_saved() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == SUMMARY_PATH:
            return httpx.Response(200, json={"error": True, "code": 400})
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    cache = MemoryCache()
    client, http_client = _client(handler, cache=cache)
    with pytest.raises(RequestRefusedError):
        client.get_activity_summary(FILE_ID)
    assert cache.entries == {}
    client.close()
    http_client.close()


def test_unreadable_response_is_not_saved() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == SUMMARY_PATH:
            return httpx.Response(200, content=b"not-json")
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    cache = MemoryCache()
    client, http_client = _client(handler, cache=cache)
    with pytest.raises(ResponseError):
        client.get_activity_summary(FILE_ID)
    assert cache.entries == {}
    client.close()
    http_client.close()


def test_disk_error_on_read_returns_the_server_response(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == SUMMARY_PATH:
            return httpx.Response(200, json=_summary_body())
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    client, http_client = _client(handler, cache=FailingCache())
    with caplog.at_level(logging.WARNING, logger="mywhoosh_api_client"):
        summary = client.get_activity_summary(FILE_ID)
    assert summary.tss == 78.4
    assert "cache read failed" in caplog.text
    assert "cache path secret" not in caplog.text
    assert FILE_ID not in caplog.text
    client.close()
    http_client.close()


def test_disk_error_on_write_returns_the_server_response(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == SUMMARY_PATH:
            return httpx.Response(200, json=_summary_body())
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    class WriteFail(MemoryCache):
        def save(self, key: str, content: bytes) -> None:
            del key, content
            raise OSError("cache path secret")

    client, http_client = _client(handler, cache=WriteFail())
    with caplog.at_level(logging.WARNING, logger="mywhoosh_api_client"):
        summary = client.get_activity_summary(FILE_ID)
    assert summary.tss == 78.4
    assert "cache write failed" in caplog.text
    assert "cache path secret" not in caplog.text
    client.close()
    http_client.close()


def test_traversal_file_id_stays_inside_the_cache_folder(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == SUMMARY_PATH:
            return httpx.Response(200, json=_summary_body())
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    folder = tmp_path / "cache"
    client, http_client = _client(handler, cache=FileCache(folder))
    client.get_activity_summary(TRAVERSAL_ID)
    names = {path.name for path in folder.iterdir()}
    assert names == {cache_filename(summary_cache_key(TRAVERSAL_ID))}
    assert TRAVERSAL_ID not in "".join(names)
    assert not (tmp_path / "x").exists()
    client.close()
    http_client.close()


def test_clear_leaves_a_foreign_file(tmp_path: Path) -> None:
    folder = tmp_path / "cache"
    cache = FileCache(folder)
    cache.save("summary:one", b"cached")
    foreign = folder / "notes.txt"
    foreign.write_text("keep", encoding="utf-8")
    cache.clear()
    assert foreign.read_text(encoding="utf-8") == "keep"
    assert cache.load("summary:one", max_age=None) is None


@posix_only
def test_file_cache_uses_owner_only_modes(tmp_path: Path) -> None:
    folder = tmp_path / "cache"
    cache = FileCache(folder)
    cache.save("fit:one", FIT)
    entry = folder / cache_filename("fit:one")
    assert entry.stat().st_mode & 0o777 == 0o600
    assert folder.stat().st_mode & 0o777 == 0o700


def test_two_clients_share_one_folder(tmp_path: Path) -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if request.url.path == SUMMARY_PATH:
            return httpx.Response(200, json=_summary_body())
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    folder = tmp_path / "cache"
    first, first_http = _client(handler, cache=FileCache(folder))
    first.get_activity_summary(FILE_ID)
    first.close()
    first_http.close()

    second, second_http = _client(handler, cache=FileCache(folder))
    summary = second.get_activity_summary(FILE_ID)
    assert summary.tss == 78.4
    assert calls["count"] == 1
    second.close()
    second_http.close()


def test_achievement_progress_is_requested_when_the_catalog_is_cached() -> None:
    seen: list[str] = []
    cache = MemoryCache()
    client, http_client = _client(_achievement_handler(seen), cache=cache)
    first = client.list_achievements()
    second = client.list_achievements()
    assert second == first
    assert seen == [CHALLENGES_PATH, PROGRESS_PATH, PROGRESS_PATH]
    client.close()
    http_client.close()


def test_logout_does_not_clear_the_cache() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == SUMMARY_PATH:
            return httpx.Response(200, json=_summary_body())
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    cache = MemoryCache()
    client, http_client = _client(handler, cache=cache)
    client.get_activity_summary(FILE_ID)
    client.logout()
    assert summary_cache_key(FILE_ID) in cache.entries
    client.close()
    http_client.close()


def test_fit_cache_key_is_not_the_file_name() -> None:
    assert FILE_ID not in cache_filename(fit_cache_key(FILE_ID))
    assert cache_filename(WORKOUTS_CACHE_KEY) != WORKOUTS_CACHE_KEY


def test_invalid_catalog_max_age_is_rejected() -> None:
    http_client = httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(500)))
    with pytest.raises(ValueError, match="catalog_max_age"):
        Client(http_client=http_client, catalog_max_age=timedelta(days=-1))
    http_client.close()


def test_file_cache_repr_does_not_include_keys(tmp_path: Path) -> None:
    cache = FileCache(tmp_path / "cache")
    cache.save(fit_cache_key(FILE_ID), FIT)
    rendered = repr(cache)
    assert FILE_ID not in rendered
    assert "FileCache" in rendered


def test_missing_file_cache_entry_is_none(tmp_path: Path) -> None:
    cache = FileCache(tmp_path / "cache")
    assert cache.load("missing", max_age=None) is None
    cache.clear()


@posix_only
def test_world_readable_cache_file_is_a_miss(tmp_path: Path) -> None:
    folder = tmp_path / "cache"
    cache = FileCache(folder)
    cache.save("fit:one", FIT)
    entry = folder / cache_filename("fit:one")
    entry.chmod(0o644)
    assert cache.load("fit:one", max_age=None) is None


def test_file_cache_without_max_age_keeps_an_old_entry(tmp_path: Path) -> None:
    folder = tmp_path / "cache"
    cache = FileCache(folder)
    cache.save("fit:one", FIT)
    entry = folder / cache_filename("fit:one")
    os.utime(entry, (1, 1))
    assert cache.load("fit:one", max_age=None) == FIT


def test_clear_skips_a_directory_in_the_cache_folder(tmp_path: Path) -> None:
    folder = tmp_path / "cache"
    cache = FileCache(folder)
    cache.save("fit:one", FIT)
    nested = folder / "nested"
    nested.mkdir()
    cache.clear()
    assert nested.is_dir()
    assert cache.load("fit:one", max_age=None) is None


def test_file_cache_treats_a_future_mtime_as_a_miss(tmp_path: Path) -> None:
    folder = tmp_path / "cache"
    cache = FileCache(folder)
    cache.save("routes", b"[]")
    entry = folder / cache_filename("routes")
    future = entry.stat().st_mtime + 3600
    os.utime(entry, (future, future))
    assert cache.load("routes", max_age=timedelta(days=1)) is None


_REJECTED = b'{"code": 401}'


def test_cached_token_rejection_is_a_miss_for_every_record() -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if request.url.path == SUMMARY_PATH:
            return httpx.Response(200, json=_summary_body())
        if request.url.path == DOWNLOAD_PATH:
            return httpx.Response(200, json={"error": False, "code": 200, "data": FILE_URL})
        if str(request.url) == FILE_URL:
            return httpx.Response(200, content=FIT)
        if request.url.path == ROUTES_PATH:
            return httpx.Response(200, json=_routes_body())
        if request.url.path == LIBRARY_PATH:
            return httpx.Response(200, json={"MyWhooshWorkoutsZipURL": ZIP_URL})
        if str(request.url) == ZIP_URL:
            return httpx.Response(200, content=_zip_bytes())
        if request.url.path == CHALLENGES_PATH:
            return httpx.Response(
                200,
                json={
                    "TotalAchievements": {
                        "General": [
                            {
                                "id": "ach-1",
                                "name": "First",
                                "categoryId": "General",
                                "amount": 10,
                            }
                        ]
                    }
                },
            )
        if request.url.path == PROGRESS_PATH:
            return httpx.Response(
                200,
                json={
                    "achievementProgressArr": [
                        {
                            "achievementId": "ach-1",
                            "achievementProgress": 4,
                            "isComplete": False,
                        }
                    ]
                },
            )
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    cache = MemoryCache()
    cache.entries[summary_cache_key(FILE_ID)] = _REJECTED
    cache.entries[fit_cache_key(FILE_ID)] = _REJECTED
    cache.entries[ROUTES_CACHE_KEY] = _REJECTED
    cache.entries[WORKOUTS_CACHE_KEY] = _REJECTED
    cache.entries[ACHIEVEMENTS_CACHE_KEY] = _REJECTED
    client, http_client = _client(handler, cache=cache)
    summary = client.get_activity_summary(FILE_ID)
    assert summary.tss == 78.4
    assert client.download_fit(FILE_ID) == FIT
    assert client.list_routes()[0].id == "17"
    assert client.list_workouts()[0].id == "42"
    achievements = client.list_achievements()
    assert achievements[0].id == "ach-1"
    assert calls["count"] == 8
    client.close()
    http_client.close()
