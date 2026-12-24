import json
import threading
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta, timezone, tzinfo

import httpx
import pytest

from mywhoosh_api_client import (
    Activity,
    Client,
    RequestRefusedError,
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


def _record(
    activity_id: str,
    *,
    started: str | None = None,
    created: str | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {"id": activity_id, "title": "Morning ride"}
    if started is not None:
        payload["startDatetime"] = started
    if created is not None:
        payload["createdAt"] = created
    return payload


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
    with pytest.raises(RequestRefusedError):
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


SINCE = datetime(2026, 12, 22, 0, 0, tzinfo=UTC)


def _dated_pages(
    pages: dict[int, list[dict[str, object]]],
) -> tuple[Callable[[httpx.Request], httpx.Response], list[int]]:
    seen: list[int] = []
    last = max(pages) if pages else 1

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        page = int(body["page"])
        seen.append(page)
        if page not in pages:
            return httpx.Response(
                200,
                json={"error": True, "code": 400, "message": "secret-status-message"},
            )
        return httpx.Response(
            200,
            json=_page(pages[page], current_page=page, total_pages=last),
        )

    return handler, seen


def test_iter_activities_since_without_timezone_raises_before_request() -> None:
    handler, seen = _dated_pages({1: [_record("a")]})
    client, http_client = _client(handler)
    with pytest.raises(ValueError, match="since"):
        client.iter_activities(since=datetime(2026, 12, 22, 0, 0))  # noqa: DTZ001
    assert seen == []
    client.close()
    http_client.close()


def test_iter_activities_since_rejects_timezone_without_offset() -> None:
    class _NoOffset(tzinfo):
        def utcoffset(self, dt: datetime | None) -> timedelta | None:
            del dt
            return None

        def dst(self, dt: datetime | None) -> timedelta | None:
            del dt
            return None

        def tzname(self, dt: datetime | None) -> str | None:
            del dt
            return None

    handler, seen = _dated_pages({1: [_record("a")]})
    client, http_client = _client(handler)
    with pytest.raises(ValueError, match="since"):
        client.iter_activities(since=datetime(2026, 12, 22, 0, 0, tzinfo=_NoOffset()))
    assert seen == []
    client.close()
    http_client.close()


def test_iter_activities_since_includes_boundary() -> None:
    handler, seen = _dated_pages(
        {
            1: [
                _record("new", started="2026-12-22T10:00:00Z", created="2026-12-22T10:05:00Z"),
                _record("edge", started="2026-12-22T00:00:00Z", created="2026-12-22T00:05:00Z"),
                _record("old", started="2026-12-21T23:00:00Z", created="2026-12-21T23:05:00Z"),
            ]
        }
    )
    client, http_client = _client(handler)
    activities = list(client.iter_activities(since=SINCE))
    assert _ids(activities) == ["new", "edge"]
    assert seen == [1]
    client.close()
    http_client.close()


def test_iter_activities_since_skips_older_started_at() -> None:
    handler, _seen = _dated_pages(
        {
            1: [
                _record("keep", started="2026-12-22T08:00:00Z", created="2026-12-22T08:05:00Z"),
                _record("drop", started="2026-12-21T08:00:00Z", created="2026-12-21T08:05:00Z"),
            ]
        }
    )
    client, http_client = _client(handler)
    activities = list(client.iter_activities(since=SINCE))
    assert _ids(activities) == ["keep"]
    client.close()
    http_client.close()


def test_iter_activities_since_stops_before_next_page() -> None:
    handler, seen = _dated_pages(
        {
            1: [
                _record("keep", started="2026-12-22T08:00:00Z", created="2026-12-22T08:05:00Z"),
                _record("old", started="2026-12-21T08:00:00Z", created="2026-12-21T08:05:00Z"),
                _record("later", started="2026-12-22T07:00:00Z", created="2026-12-22T07:05:00Z"),
            ],
            2: [_record("page2", started="2026-12-22T06:00:00Z", created="2026-12-22T06:05:00Z")],
        }
    )
    client, http_client = _client(handler)
    activities = list(client.iter_activities(since=SINCE))
    assert _ids(activities) == ["keep"]
    assert seen == [1]
    client.close()
    http_client.close()


def test_iter_activities_since_yields_late_upload_sorted_by_started_at() -> None:
    handler, seen = _dated_pages(
        {
            1: [
                _record("new", started="2026-12-22T12:00:00Z", created="2026-12-22T12:05:00Z"),
                _record("late", started="2026-12-22T08:00:00Z", created="2026-12-22T18:00:00Z"),
                _record("old", started="2026-12-21T10:00:00Z", created="2026-12-21T10:05:00Z"),
            ],
            2: [_record("older", started="2026-12-20T10:00:00Z", created="2026-12-20T10:05:00Z")],
        }
    )
    client, http_client = _client(handler)
    activities = list(client.iter_activities(since=SINCE))
    assert _ids(activities) == ["new", "late"]
    assert seen == [1]
    client.close()
    http_client.close()


def test_iter_activities_since_keeps_reading_after_recently_uploaded_old_ride() -> None:
    handler, seen = _dated_pages(
        {
            1: [
                _record("new", started="2026-12-22T12:00:00Z", created="2026-12-22T12:05:00Z"),
                _record("old-late", started="2026-12-20T10:00:00Z", created="2026-12-22T11:00:00Z"),
                _record("also", started="2026-12-22T09:00:00Z", created="2026-12-22T09:05:00Z"),
                _record("stop", started="2026-12-21T10:00:00Z", created="2026-12-21T10:05:00Z"),
            ],
            2: [_record("page2", started="2026-12-22T08:00:00Z", created="2026-12-22T08:05:00Z")],
        }
    )
    client, http_client = _client(handler)
    activities = list(client.iter_activities(since=SINCE))
    assert _ids(activities) == ["new", "also"]
    assert seen == [1]
    client.close()
    http_client.close()


def test_iter_activities_since_uses_created_at_when_started_at_missing() -> None:
    handler, _seen = _dated_pages(
        {
            1: [
                _record("created-new", created="2026-12-22T08:00:00Z"),
                _record("created-old", created="2026-12-21T08:00:00Z"),
            ]
        }
    )
    client, http_client = _client(handler)
    activities = list(client.iter_activities(since=SINCE))
    assert _ids(activities) == ["created-new"]
    client.close()
    http_client.close()


def test_iter_activities_since_yields_when_both_dates_missing() -> None:
    handler, seen = _dated_pages(
        {
            1: [
                _record("undated"),
                _record("keep", started="2026-12-22T08:00:00Z", created="2026-12-22T08:05:00Z"),
            ],
            2: [_record("old", started="2026-12-21T08:00:00Z", created="2026-12-21T08:05:00Z")],
        }
    )
    client, http_client = _client(handler)
    activities = list(client.iter_activities(since=SINCE))
    assert _ids(activities) == ["undated", "keep"]
    assert seen == [1, 2]
    client.close()
    http_client.close()


def test_iter_activities_since_missing_created_at_does_not_stop() -> None:
    handler, seen = _dated_pages(
        {
            1: [
                _record("no-created", started="2026-12-22T08:00:00Z"),
                _record("keep", started="2026-12-22T07:00:00Z", created="2026-12-22T07:05:00Z"),
            ],
            2: [_record("old", started="2026-12-21T08:00:00Z", created="2026-12-21T08:05:00Z")],
        }
    )
    client, http_client = _client(handler)
    activities = list(client.iter_activities(since=SINCE))
    assert _ids(activities) == ["no-created", "keep"]
    assert seen == [1, 2]
    client.close()
    http_client.close()


def test_iter_activities_since_yields_created_before_started() -> None:
    handler, seen = _dated_pages(
        {
            1: [
                _record(
                    "skew",
                    started="2026-12-22T08:00:00Z",
                    created="2026-12-21T08:00:00Z",
                )
            ]
        }
    )
    client, http_client = _client(handler)
    activities = list(client.iter_activities(since=SINCE))
    assert _ids(activities) == ["skew"]
    assert seen == [1]
    client.close()
    http_client.close()


def test_iter_activities_since_keeps_records_with_invalid_dates() -> None:
    handler, seen = _dated_pages(
        {
            1: [
                {
                    "id": "bad-started",
                    "title": "Morning ride",
                    "startDatetime": "not-a-date",
                    "createdAt": "2026-12-22T08:05:00Z",
                },
                {
                    "id": "bad-both",
                    "title": "Morning ride",
                    "startDatetime": "also-bad",
                    "createdAt": "still-bad",
                },
                {
                    "id": "bad-created",
                    "title": "Morning ride",
                    "startDatetime": "2026-12-22T07:00:00Z",
                    "createdAt": "bad-created-at",
                },
            ],
            2: [
                _record("old", started="2026-12-21T08:00:00Z", created="2026-12-21T08:05:00Z"),
            ],
        }
    )
    client, http_client = _client(handler)
    activities = list(client.iter_activities(since=SINCE))
    assert _ids(activities) == ["bad-started", "bad-both", "bad-created"]
    assert activities[0].started_at is None
    assert activities[1].started_at is None
    assert activities[1].created_at is None
    assert activities[2].created_at is None
    assert seen == [1, 2]
    client.close()
    http_client.close()


def test_iter_activities_since_accepts_other_timezone() -> None:
    plus_three = timezone(timedelta(hours=3))
    handler, _seen = _dated_pages(
        {1: [_record("keep", started="2026-12-22T08:00:00Z", created="2026-12-22T08:05:00Z")]}
    )
    client, http_client = _client(handler)
    activities = list(client.iter_activities(since=datetime(2026, 12, 22, 3, 0, tzinfo=plus_three)))
    assert _ids(activities) == ["keep"]
    client.close()
    http_client.close()
