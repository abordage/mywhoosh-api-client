import json
import threading
from collections.abc import Callable, Sequence

import httpx
import pytest

from mywhoosh_api_client import (
    Activity,
    Client,
    ResponseError,
    Session,
    TransportError,
)
from mywhoosh_api_client._session import MemorySessionStore

ACCESS = "secret-token"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
) -> tuple[Client, httpx.Client]:
    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(http_client=http_client, session_store=store)
    return client, http_client


def _record(activity_id: str) -> dict[str, object]:
    return {"id": activity_id, "title": "Morning ride"}


def _page(
    records: Sequence[object],
    *,
    current_page: int | None,
    total_pages: int | None,
) -> dict[str, object]:
    data: dict[str, object] = {"results": records}
    if current_page is not None:
        data["currentPage"] = current_page
    if total_pages is not None:
        data["totalPages"] = total_pages
    return {
        "error": False,
        "code": 200,
        "message": "secret-status-message",
        "display": False,
        "data": data,
    }


def _ids(activities: list[Activity]) -> list[str]:
    return [activity.id for activity in activities]


def _fixed_pages(
    pages: dict[int, list[str]],
    *,
    total_pages: int | None = None,
    current_page: int | None = None,
    past_end_error: bool = True,
) -> tuple[Callable[[httpx.Request], httpx.Response], list[int]]:
    seen: list[int] = []
    last = max(pages) if pages else 1
    reported_total = last if total_pages is None else total_pages

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        page = int(body["page"])
        seen.append(page)
        if page not in pages:
            if past_end_error:
                return httpx.Response(
                    200,
                    json={"error": True, "code": 400, "message": "secret-status-message"},
                )
            return httpx.Response(
                200,
                json=_page([], current_page=page, total_pages=reported_total),
            )
        records = [_record(activity_id) for activity_id in pages[page]]
        return httpx.Response(
            200,
            json=_page(
                records,
                current_page=page if current_page is None else current_page,
                total_pages=reported_total,
            ),
        )

    return handler, seen


def test_iter_activities_reads_several_pages() -> None:
    handler, seen = _fixed_pages({1: ["a", "b"], 2: ["c"]})
    client, http_client = _client(handler)
    activities = list(client.iter_activities())
    assert _ids(activities) == ["a", "b", "c"]
    assert seen == [1, 2]
    client.close()
    http_client.close()


def test_iter_activities_one_page_is_one_request() -> None:
    handler, seen = _fixed_pages({1: ["a"]})
    client, http_client = _client(handler)
    activities = list(client.iter_activities())
    assert _ids(activities) == ["a"]
    assert seen == [1]
    client.close()
    http_client.close()


def test_iter_activities_empty_account() -> None:
    handler, seen = _fixed_pages({1: []})
    client, http_client = _client(handler)
    activities = list(client.iter_activities())
    assert activities == []
    assert seen == [1]
    client.close()
    http_client.close()


def test_iter_activities_missing_total_pages() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        return httpx.Response(
            200,
            json=_page([_record("a")], current_page=int(body["page"]), total_pages=None),
        )

    client, http_client = _client(handler)
    with pytest.raises(ResponseError, match="totalPages"):
        list(client.iter_activities())
    client.close()
    http_client.close()


def test_iter_activities_foreign_current_page() -> None:
    handler, seen = _fixed_pages({1: ["a"], 2: ["b"]}, current_page=9)
    client, http_client = _client(handler)
    with pytest.raises(ResponseError, match="current_page"):
        list(client.iter_activities())
    assert seen == [1]
    client.close()
    http_client.close()


def test_iter_activities_skips_shifted_duplicate() -> None:
    pages = {1: ["a", "b"], 2: ["b", "c"]}
    handler, seen = _fixed_pages(pages)
    client, http_client = _client(handler)
    activities = list(client.iter_activities())
    assert _ids(activities) == ["a", "b", "c"]
    assert seen == [1, 2]
    client.close()
    http_client.close()


def test_iter_activities_continues_after_repeated_page() -> None:
    handler, seen = _fixed_pages({1: ["a", "b"], 2: ["a", "b"], 3: ["c"]})
    client, http_client = _client(handler)
    activities = list(client.iter_activities())
    assert _ids(activities) == ["a", "b", "c"]
    assert seen == [1, 2, 3]
    client.close()
    http_client.close()


def test_iter_activities_uses_grown_total_pages() -> None:
    seen: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        page = int(body["page"])
        seen.append(page)
        if page == 1:
            return httpx.Response(
                200,
                json=_page([_record("a")], current_page=1, total_pages=2),
            )
        if page == 2:
            return httpx.Response(
                200,
                json=_page([_record("b")], current_page=2, total_pages=3),
            )
        if page == 3:
            return httpx.Response(
                200,
                json=_page([_record("c")], current_page=3, total_pages=3),
            )
        return httpx.Response(200, json={"error": True, "code": 400, "message": "x"})

    client, http_client = _client(handler)
    activities = list(client.iter_activities())
    assert _ids(activities) == ["a", "b", "c"]
    assert seen == [1, 2, 3]
    client.close()
    http_client.close()


def test_iter_activities_error_on_second_page() -> None:
    seen: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        page = int(body["page"])
        seen.append(page)
        if page == 1:
            return httpx.Response(
                200,
                json=_page([_record("a")], current_page=1, total_pages=2),
            )
        return httpx.Response(200, json={"error": True, "code": 400, "message": "x"})

    client, http_client = _client(handler)
    iterator = client.iter_activities()
    first = next(iterator)
    assert first.id == "a"
    with pytest.raises(ResponseError):
        next(iterator)
    assert seen == [1, 2]
    client.close()
    http_client.close()


def test_iter_activities_stop_after_first_record_skips_second_page() -> None:
    handler, seen = _fixed_pages({1: ["a", "b"], 2: ["c"]})
    client, http_client = _client(handler)
    iterator = client.iter_activities()
    first = next(iterator)
    assert first.id == "a"
    assert seen == [1]
    client.close()
    http_client.close()


def test_iter_activities_does_not_request_until_first_next() -> None:
    handler, seen = _fixed_pages({1: ["a"]})
    client, http_client = _client(handler)
    iterator = client.iter_activities()
    assert seen == []
    first = next(iterator)
    assert first.id == "a"
    assert seen == [1]
    client.close()
    http_client.close()


def test_iter_activities_close_between_pages() -> None:
    handler, seen = _fixed_pages({1: ["a"], 2: ["b"]})
    client, http_client = _client(handler)
    iterator = client.iter_activities()
    first = next(iterator)
    assert first.id == "a"
    client.close()
    with pytest.raises(TransportError, match="closed"):
        next(iterator)
    assert seen == [1]
    http_client.close()


def test_iter_activities_other_thread_can_request_during_iteration() -> None:
    handler, seen = _fixed_pages({1: ["a", "b"], 2: ["c"]})
    client, http_client = _client(handler)
    iterator = client.iter_activities()
    first = next(iterator)
    assert first.id == "a"
    result: list[str] = []

    def worker() -> None:
        page = client.list_activities(page=1)
        result.extend(activity.id for activity in page.activities)

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert result == ["a", "b"]
    rest = list(iterator)
    assert _ids(rest) == ["b", "c"]
    assert seen[0] == 1
    client.close()
    http_client.close()


def test_iter_activities_missing_current_page() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_page([_record("a")], current_page=None, total_pages=1),
        )

    client, http_client = _client(handler)
    with pytest.raises(ResponseError, match="currentPage"):
        list(client.iter_activities())
    client.close()
    http_client.close()
