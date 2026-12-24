import traceback
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from mywhoosh_api_client import (
    AchievementCategory,
    APIError,
    AuthenticationError,
    Client,
    ResponseError,
    Session,
    TransportError,
)
from mywhoosh_api_client._achievements import CHALLENGES_PATH, PROGRESS_PATH
from mywhoosh_api_client._login import LOGIN_PATH
from mywhoosh_api_client._routes import ROUTES_PATH
from mywhoosh_api_client._session import MemorySessionStore

USERNAME = "rider@example.test"
CALLER_VALUE = "secret-password"
ACCESS = "secret-token"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"
WHOOSH_ID = "whoosh-secret-id"
ACHIEVEMENT_ID = "ach-secret-1"
ACHIEVEMENT_NAME = "Secret achievement name"
DESCRIPTION = "Secret achievement description"
ROUTE_ID = "17"


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    token: str | None = ACCESS,
    whoosh_id: str | None = WHOOSH_ID,
    username: str | None = None,
    password: str | None = None,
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


def _achievement(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "id": ACHIEVEMENT_ID,
        "name": f"  {ACHIEVEMENT_NAME}  ",
        "description": f"  {DESCRIPTION}  ",
        "categoryId": "General",
        "type": "Distance",
        "amount": 10,
        "routeId": ROUTE_ID,
        "frequency": "hidden-frequency",
        "statType": "hidden-stat",
        "mapId": "hidden-map",
        "isRewardCompleted": True,
    }
    payload.update(overrides)
    return payload


def _catalog(*sections: tuple[str, list[object]]) -> dict[str, object]:
    totals: dict[str, object] = {}
    if not sections:
        totals["General"] = [_achievement()]
    for name, items in sections:
        totals[name] = items
    return {"TotalAchievements": totals}


def _progress(*items: dict[str, object]) -> dict[str, object]:
    records = list(items) or [
        {
            "achievementId": ACHIEVEMENT_ID,
            "achievementProgress": 4,
            "isComplete": False,
        }
    ]
    return {"achievementProgressArr": records}


def _handler(
    catalog: object | None = None,
    progress: object | None = None,
    *,
    seen: dict[str, str] | None = None,
) -> Callable[[httpx.Request], httpx.Response]:
    catalog_body = _catalog() if catalog is None else catalog
    progress_body = _progress() if progress is None else progress

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen["path"] = request.url.path
            seen["query"] = str(request.url.query)
            seen["authorization"] = request.headers.get("Authorization", "")
        if request.url.path == CHALLENGES_PATH:
            if seen is not None:
                seen["catalog_query"] = request.url.params.get("sportType", "")
            return httpx.Response(200, json=catalog_body)
        if request.url.path == PROGRESS_PATH:
            if seen is not None:
                seen["progress_user"] = request.url.params.get("UserId", "")
                seen["progress_query"] = request.url.params.get("sportType", "")
            return httpx.Response(200, json=progress_body)
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    return handler


def test_list_achievements_reads_catalog_and_progress() -> None:
    seen: dict[str, str] = {}
    client, http_client, _store = _client(_handler(seen=seen))
    achievements = client.list_achievements()
    assert len(achievements) == 1
    item = achievements[0]
    assert item.id == ACHIEVEMENT_ID
    assert item.name == ACHIEVEMENT_NAME
    assert item.description == DESCRIPTION
    assert item.category is AchievementCategory.GENERAL
    assert item.goal == 10.0
    assert item.progress == 4.0
    assert item.completed is False
    assert item.route_id == ROUTE_ID
    assert seen["catalog_query"] == "Cycling"
    assert seen["progress_user"] == WHOOSH_ID
    assert seen["progress_query"] == "Cycling"
    assert seen["authorization"] == f"Bearer {ACCESS}"
    item_repr = (
        f"Achievement(id={ACHIEVEMENT_ID!r}, name={ACHIEVEMENT_NAME!r}, "
        "category=<AchievementCategory.GENERAL: 'general'>)"
    )
    assert repr(item) == item_repr
    assert DESCRIPTION not in repr(item)
    assert "progress" not in repr(item)
    assert "completed" not in repr(item)
    assert "hidden-frequency" not in repr(item)
    client.close()
    http_client.close()


def test_list_achievements_keeps_a_new_section_and_ignores_top_level_season_pass() -> None:
    catalog = _catalog(
        ("General", [_achievement()]),
        ("Events", [_achievement(id="event-secret", name="Event secret", categoryId="Arcade")]),
    )
    catalog["SeasonPass"] = [_achievement(id="season-secret", name="Season secret")]
    client, http_client, _store = _client(_handler(catalog, _progress()))
    achievements = client.list_achievements()
    assert [item.id for item in achievements] == [ACHIEVEMENT_ID, "event-secret"]
    assert achievements[1].category is AchievementCategory.ARCADE
    client.close()
    http_client.close()


def test_map_completion_with_general_is_world() -> None:
    catalog = _catalog(
        ("MapCompletion", [_achievement(categoryId="General", type="MapCompletion")]),
    )
    client, http_client, _store = _client(_handler(catalog))
    assert client.list_achievements()[0].category is AchievementCategory.WORLD
    client.close()
    http_client.close()


def test_unknown_category_is_unknown() -> None:
    catalog = _catalog(("General", [_achievement(categoryId="Seasonal")]))
    client, http_client, _store = _client(_handler(catalog))
    assert client.list_achievements()[0].category is AchievementCategory.UNKNOWN
    client.close()
    http_client.close()


def test_incomplete_accumulative_time_progress_is_minutes() -> None:
    catalog = _catalog(
        (
            "General",
            [_achievement(type="Time", isAccumulative=True, amount=5)],
        )
    )
    progress = _progress(
        {"achievementId": ACHIEVEMENT_ID, "achievementProgress": 120, "isComplete": False}
    )
    client, http_client, _store = _client(_handler(catalog, progress))
    item = client.list_achievements()[0]
    assert item.goal == 5.0
    assert item.progress == 2.0
    assert item.completed is False
    client.close()
    http_client.close()


def test_completed_accumulative_time_progress_stays_in_minutes() -> None:
    catalog = _catalog(
        (
            "General",
            [_achievement(type="Time", isAccumulative=True, amount=5)],
        )
    )
    progress = _progress(
        {"achievementId": ACHIEVEMENT_ID, "achievementProgress": 5, "isComplete": True}
    )
    client, http_client, _store = _client(_handler(catalog, progress))
    item = client.list_achievements()[0]
    assert item.progress == 5.0
    assert item.completed is True
    client.close()
    http_client.close()


def test_time_without_accumulative_is_not_divided() -> None:
    catalog = _catalog(("General", [_achievement(type="Time", amount=5)]))
    progress = _progress(
        {"achievementId": ACHIEVEMENT_ID, "achievementProgress": 120, "isComplete": False}
    )
    client, http_client, _store = _client(_handler(catalog, progress))
    assert client.list_achievements()[0].progress == 120.0
    client.close()
    http_client.close()


def test_missing_progress_record_leaves_progress_empty() -> None:
    client, http_client, _store = _client(_handler(progress={"achievementProgressArr": []}))
    item = client.list_achievements()[0]
    assert item.progress is None
    assert item.completed is False
    client.close()
    http_client.close()


def test_unknown_and_duplicate_progress_records_are_ignored() -> None:
    progress = _progress(
        {"achievementId": "unknown-secret", "achievementProgress": 9, "isComplete": True},
        {"achievementId": ACHIEVEMENT_ID, "achievementProgress": 4, "isComplete": False},
        {"achievementId": ACHIEVEMENT_ID, "achievementProgress": 10, "isComplete": True},
    )
    client, http_client, _store = _client(_handler(progress=progress))
    item = client.list_achievements()[0]
    assert item.progress == 4.0
    assert item.completed is False
    client.close()
    http_client.close()


def test_incomplete_flag_wins_over_progress_above_goal() -> None:
    progress = _progress(
        {"achievementId": ACHIEVEMENT_ID, "achievementProgress": 12, "isComplete": False}
    )
    client, http_client, _store = _client(_handler(progress=progress))
    item = client.list_achievements()[0]
    assert item.progress == 12.0
    assert item.goal == 10.0
    assert item.completed is False
    client.close()
    http_client.close()


def test_empty_description_and_missing_route_id_are_none() -> None:
    catalog = _catalog(("General", [_achievement(description="   ", routeId=None)]))
    client, http_client, _store = _client(_handler(catalog))
    item = client.list_achievements()[0]
    assert item.description is None
    assert item.route_id is None
    client.close()
    http_client.close()


def test_missing_optional_catalog_fields_use_defaults() -> None:
    item = _achievement()
    del item["description"]
    item["type"] = ""
    del item["categoryId"]
    item["routeId"] = ""
    catalog = _catalog(("General", [item, _achievement(name="Later duplicate")]))
    client, http_client, _store = _client(_handler(catalog, {"achievementProgressArr": []}))
    achievements = client.list_achievements()
    assert len(achievements) == 1
    assert achievements[0].description is None
    assert achievements[0].category is AchievementCategory.UNKNOWN
    assert achievements[0].name == ACHIEVEMENT_NAME
    client.close()
    http_client.close()


def test_map_completion_without_category_is_world() -> None:
    item = _achievement(type="MapCompletion")
    del item["categoryId"]
    catalog = _catalog(("MapCompletion", [item]))
    client, http_client, _store = _client(_handler(catalog))
    assert client.list_achievements()[0].category is AchievementCategory.WORLD
    client.close()
    http_client.close()


def test_numeric_ids_become_strings() -> None:
    catalog = _catalog(("General", [_achievement(id=21, routeId=17)]))
    progress = _progress({"achievementId": "21", "achievementProgress": 1, "isComplete": False})
    client, http_client, _store = _client(_handler(catalog, progress))
    item = client.list_achievements()[0]
    assert item.id == "21"
    assert item.route_id == "17"
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    ("catalog", "progress", "field"),
    [
        (_catalog(("General", [_achievement(id="")])), _progress(), "id"),
        (_catalog(("General", [_achievement(id=True)])), _progress(), "achievements response"),
        (_catalog(("General", [_achievement(name="   ")])), _progress(), "name"),
        (_catalog(("General", [_achievement(name=1)])), _progress(), "name"),
        (_catalog(("General", [_achievement(description=1)])), _progress(), "description"),
        (_catalog(("General", [_achievement(categoryId=1)])), _progress(), "category"),
        (
            _catalog(("MapCompletion", [_achievement(type="MapCompletion", categoryId=1)])),
            _progress(),
            "category",
        ),
        (_catalog(("General", [_achievement(amount=-1)])), _progress(), "goal"),
        (_catalog(("General", [_achievement(amount="10")])), _progress(), "goal"),
        (_catalog(("General", [_achievement(routeId=True)])), _progress(), "route_id"),
        (_catalog(("General", [_achievement(type=1)])), _progress(), "type"),
        (
            _catalog(("General", [_achievement(isAccumulative="yes")])),
            _progress(),
            "isAccumulative",
        ),
        ({"TotalAchievements": []}, _progress(), "TotalAchievements:dict_type"),
        ({"TotalAchievements": {"General": "bad"}}, _progress(), "General:list_type"),
        (_catalog(("General", ["bad"])), _progress(), "dict_type"),
        (
            _catalog(),
            _progress(
                {"achievementId": ACHIEVEMENT_ID, "achievementProgress": -1, "isComplete": False}
            ),
            "progress",
        ),
        (
            _catalog(),
            _progress(
                {"achievementId": ACHIEVEMENT_ID, "achievementProgress": 1, "isComplete": "no"}
            ),
            "completed",
        ),
        (_catalog(), {"achievementProgressArr": {}}, "achievementProgressArr:list_type"),
        (_catalog(), {"achievementProgressArr": ["bad"]}, "dict_type"),
        (
            _catalog(),
            _progress({"achievementId": "", "achievementProgress": 1, "isComplete": False}),
            "id",
        ),
        (
            _catalog(),
            _progress({"achievementId": True, "achievementProgress": 1, "isComplete": False}),
            "achievement progress response",
        ),
    ],
)
def test_invalid_achievement_field_raises_without_value(
    catalog: object,
    progress: object,
    field: str,
) -> None:
    client, http_client, _store = _client(_handler(catalog, progress))
    with pytest.raises(ResponseError, match=field) as caught:
        client.list_achievements()
    text = "".join(traceback.format_exception(caught.type, caught.value, caught.tb))
    assert ACHIEVEMENT_NAME not in text
    assert DESCRIPTION not in text
    client.close()
    http_client.close()


def test_http_401_on_progress_logs_in_once_and_keeps_the_catalog() -> None:
    calls = {"login": 0, "catalog": 0, "progress": 0}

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
        if request.url.path == CHALLENGES_PATH:
            calls["catalog"] += 1
            return httpx.Response(200, json=_catalog())
        if request.url.path == PROGRESS_PATH:
            calls["progress"] += 1
            if calls["progress"] == 1:
                return httpx.Response(401, json={"message": "denied"})
            return httpx.Response(200, json=_progress())
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    client, http_client, _store = _client(handler, username=USERNAME, password=CALLER_VALUE)
    achievements = client.list_achievements()
    assert len(achievements) == 1
    assert calls == {"login": 1, "catalog": 1, "progress": 2}
    client.close()
    http_client.close()


def test_http_401_without_reauth_rejects_the_token() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "denied"})

    client, http_client, _store = _client(handler)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client.list_achievements()
    client.close()
    http_client.close()


def test_missing_whoosh_id_rejects_list_achievements() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler, whoosh_id=None)
    with pytest.raises(AuthenticationError, match="whoosh_id is missing"):
        client.list_achievements()
    client.close()
    http_client.close()


def test_missing_token_rejects_list_achievements() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler, token=None)
    with pytest.raises(AuthenticationError, match="token is missing"):
        client.list_achievements()
    client.close()
    http_client.close()


def test_closed_client_rejects_list_achievements() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_catalog())

    client, http_client, _store = _client(handler)
    client.close()
    with pytest.raises(TransportError, match="client is closed"):
        client.list_achievements()
    http_client.close()


def test_http_500_raises_api_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    client, http_client, _store = _client(handler)
    with pytest.raises(APIError) as caught:
        client.list_achievements()
    assert caught.value.status_code == 500
    client.close()
    http_client.close()


def test_achievements_response_must_be_json() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == CHALLENGES_PATH:
            return httpx.Response(200, content=b"not-json")
        return httpx.Response(200, json=_progress())

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="not JSON"):
        client.list_achievements()
    client.close()
    http_client.close()


def _route() -> dict[str, object]:
    return {
        "Id": 17,
        "Name": "Secret route name",
        "Description": "",
        "Km": 12,
        "Elevation": 80,
        "Difficulty": 1,
        "RouteType": "E_Circuit",
        "bIsAvailableForFreeRide": True,
    }


def _recipe_source() -> str:
    text = (Path(__file__).parents[1] / "docs" / "achievements.md").read_text(encoding="utf-8")
    blocks: list[str] = []
    current: list[str] | None = None
    for line in text.splitlines():
        if line.startswith("```python"):
            current = []
            continue
        if current is not None and line.startswith("```"):
            blocks.append("\n".join(current))
            current = None
            continue
        if current is not None:
            current.append(line)
    return next(block for block in blocks if "remaining" in block)


def test_docs_example_prints_unfinished_free_ride_routes(
    capsys: pytest.CaptureFixture[str],
) -> None:
    catalog = _catalog(
        (
            "MapCompletion",
            [
                _achievement(id="done-secret", type="MapCompletion", routeId="17"),
                _achievement(id="open-secret", type="MapCompletion", routeId="18"),
                _achievement(id="no-route", type="MapCompletion", routeId=None),
            ],
        )
    )
    progress = _progress(
        {"achievementId": "done-secret", "achievementProgress": 1, "isComplete": True},
        {"achievementId": "open-secret", "achievementProgress": 0, "isComplete": False},
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == CHALLENGES_PATH:
            return httpx.Response(200, json=catalog)
        if request.url.path == PROGRESS_PATH:
            return httpx.Response(200, json=progress)
        if request.url.path == ROUTES_PATH:
            return httpx.Response(
                200,
                json=[
                    {
                        "WorldName": "Secret world",
                        "Routes": [
                            _route(),
                            {
                                **_route(),
                                "Id": 18,
                                "Name": "Open route",
                                "Km": 20,
                            },
                            {
                                **_route(),
                                "Id": 19,
                                "Name": "Closed route",
                                "bIsAvailableForFreeRide": False,
                            },
                        ],
                    }
                ],
            )
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    client, http_client, _store = _client(handler)
    namespace: dict[str, object] = {"client": client}
    exec(compile(_recipe_source(), "docs/achievements.md", "exec"), namespace)  # noqa: S102
    captured = capsys.readouterr()
    assert captured.out == "Secret world Open route 20.0\n"
    client.close()
    http_client.close()
