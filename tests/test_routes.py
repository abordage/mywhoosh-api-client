import traceback
from collections.abc import Callable

import httpx
import pytest

from mywhoosh_api_client import (
    APIError,
    AuthenticationError,
    Client,
    RequestRefusedError,
    ResponseError,
    RouteSegmentType,
    RouteType,
    Session,
    TransportError,
)
from mywhoosh_api_client._login import LOGIN_PATH
from mywhoosh_api_client._routes import ROUTES_PATH
from mywhoosh_api_client._session import MemorySessionStore

USERNAME = "rider@example.test"
CALLER_VALUE = "secret-password"
ACCESS = "secret-token"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"
ROUTE_ID = 17
ROUTE_NAME = "Secret route name"
WORLD_NAME = "Secret world"
DESCRIPTION = "Secret route description"
SEGMENT_ID = "gate-secret-1"
SEGMENT_NAME = "Secret climb name"
SEGMENT_DESCRIPTION = "Secret segment description"


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    token: str | None = ACCESS,
) -> tuple[Client, httpx.Client, MemorySessionStore]:
    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=token))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client,
        session_store=store,
    )
    return client, http_client, store


def _route(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "Id": ROUTE_ID,
        "Name": ROUTE_NAME,
        "Description": DESCRIPTION,
        "Km": 12,
        "Elevation": 80.5,
        "Difficulty": 0,
        "RouteType": "E_Circuit",
        "bIsAvailableForFreeRide": True,
        "InternalName": "hidden-internal",
    }
    payload.update(overrides)
    return payload


def _world(
    routes: list[object] | None = None,
    **overrides: object,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "Name": "0",
        "WorldName": WORLD_NAME,
        "Routes": [_route()] if routes is None else routes,
    }
    payload.update(overrides)
    return payload


def test_list_routes_reads_worlds_in_server_order() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["host"] = request.url.host
        seen["path"] = request.url.path
        seen["method"] = request.method
        seen["authorization"] = request.headers.get("Authorization", "")
        return httpx.Response(
            200,
            json=[
                _world([]),
                _world(
                    [
                        _route(),
                        _route(
                            Id=18,
                            Name="Second route",
                            Description="",
                            Km=30.5,
                            Elevation=10,
                            Difficulty=3,
                            RouteType="E_SprintWithLoop",
                            bIsAvailableForFreeRide=False,
                        ),
                    ]
                ),
            ],
        )

    client, http_client, _store = _client(handler)
    routes = client.list_routes()
    assert [route.id for route in routes] == ["17", "18"]
    first = routes[0]
    assert first.name == ROUTE_NAME
    assert first.world == WORLD_NAME
    assert first.distance_km == 12.0
    assert first.elevation_m == 80.5
    assert first.difficulty == 0
    assert first.type is RouteType.CIRCUIT
    assert first.description == DESCRIPTION
    assert first.available_for_free_ride is True
    assert first.segments == ()
    second = routes[1]
    assert second.description is None
    assert second.distance_km == 30.5
    assert second.elevation_m == 10.0
    assert second.type is RouteType.SPRINT_WITH_LOOP
    assert second.available_for_free_ride is False
    assert seen["host"] == "services.mywhoosh.com"
    assert seen["path"] == ROUTES_PATH
    assert seen["method"] == "GET"
    assert seen["authorization"] == f"Bearer {ACCESS}"
    assert repr(first) == f"Route(id='17', name={ROUTE_NAME!r}, world={WORLD_NAME!r})"
    assert DESCRIPTION not in repr(first)
    assert "hidden-internal" not in repr(first)
    assert "segments" not in repr(first)
    client.close()
    http_client.close()


def test_list_routes_maps_unknown_type() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[_world([_route(RouteType="E_Other")])])

    client, http_client, _store = _client(handler)
    route = client.list_routes()[0]
    assert route.type is RouteType.UNKNOWN
    client.close()
    http_client.close()


def test_list_routes_maps_sprint() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[_world([_route(RouteType="E_Sprint")])])

    client, http_client, _store = _client(handler)
    assert client.list_routes()[0].type is RouteType.SPRINT
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"Name": WORLD_NAME, "Routes": [_route()]}, "world"),
        (_world(Routes="bad"), "routes:list_type"),
        (_world([_route(Id=True)]), "id"),
        (_world([_route(Name="")]), "name"),
        (_world([_route(Km=-1)]), "distance_km"),
        (_world([_route(Elevation="80")]), "elevation_m"),
        (_world([_route(Difficulty=True)]), "difficulty"),
        (_world([_route(RouteType=1)]), "type"),
        (_world([_route(Description=1)]), "description"),
        (_world([_route(bIsAvailableForFreeRide=1)]), "available_for_free_ride"),
        (_world(["bad"]), "dict_type"),
    ],
)
def test_invalid_route_field_raises_without_value(payload: object, field: str) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        body = payload if isinstance(payload, list) else [payload]
        return httpx.Response(200, json=body)

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match=field) as caught:
        client.list_routes()
    text = "".join(traceback.format_exception(caught.type, caught.value, caught.tb))
    assert ROUTE_NAME not in text
    assert WORLD_NAME not in text
    assert DESCRIPTION not in text
    client.close()
    http_client.close()


def test_duplicate_route_id_raises() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[_world([_route(), _route()])])

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="duplicate"):
        client.list_routes()
    client.close()
    http_client.close()


def test_routes_response_must_be_a_list() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": []})

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="not a list"):
        client.list_routes()
    client.close()
    http_client.close()


def test_list_routes_retries_503_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    calls = {"count": 0}
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", sleeps.append)

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(503)
        return httpx.Response(200, json=[_world()])

    client, http_client, _store = _client(handler)
    routes = client.list_routes()
    assert len(routes) == 1
    assert calls["count"] == 2
    assert sleeps == [0.5]
    client.close()
    http_client.close()


def test_missing_token_rejects_list_routes() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler, token=None)
    with pytest.raises(AuthenticationError, match="token is missing"):
        client.list_routes()
    client.close()
    http_client.close()


def test_closed_client_rejects_list_routes() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    client, http_client, _store = _client(handler)
    client.close()
    with pytest.raises(TransportError, match="client is closed"):
        client.list_routes()
    http_client.close()


def test_http_500_raises_api_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    client, http_client, _store = _client(handler)
    with pytest.raises(APIError) as caught:
        client.list_routes()
    assert caught.value.status_code == 500
    client.close()
    http_client.close()


def test_routes_response_must_be_json() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not-json")

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match="not JSON"):
        client.list_routes()
    client.close()
    http_client.close()


def test_body_code_401_rejects_the_token() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 401})

    client, http_client, _store = _client(handler)
    with pytest.raises(AuthenticationError, match="token was rejected"):
        client.list_routes()
    client.close()
    http_client.close()


def test_body_code_401_with_reauth_logs_in_once_more() -> None:
    calls = {"login": 0, "list": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOGIN_PATH:
            calls["login"] += 1
            return httpx.Response(
                200,
                json={
                    "Success": True,
                    "AccessToken": ACCESS,
                    "WhooshId": "whoosh-secret-id",
                },
            )
        calls["list"] += 1
        if calls["list"] == 1:
            return httpx.Response(200, json={"code": 401})
        return httpx.Response(200, json=[_world()])

    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(
        http_client=http_client,
        session_store=store,
        username=USERNAME,
        password=CALLER_VALUE,
    )
    routes = client.list_routes()
    assert len(routes) == 1
    assert calls == {"login": 1, "list": 2}
    client.close()
    http_client.close()


def test_body_code_500_raises_request_refused_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 500, "status": False})

    client, http_client, _store = _client(handler)
    with pytest.raises(RequestRefusedError, match="routes response failed with code 500"):
        client.list_routes()
    client.close()
    http_client.close()


def _segment(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "GateId": SEGMENT_ID,
        "GateName": f"  {SEGMENT_NAME}  ",
        "GateType": 4,
        "TotalDistance": 5.2,
        "Elevation": 120,
        "Description": SEGMENT_DESCRIPTION,
    }
    payload.update(overrides)
    return payload


def test_list_routes_reads_climbs_and_sprints_in_server_order() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[
                _world(
                    [_route(SegmentStructIdsArray=[SEGMENT_ID, "gate-secret-2", "missing-gate"])],
                    SegmentGates=[
                        _segment(),
                        _segment(
                            GateId="gate-secret-2",
                            GateName="Secret sprint name",
                            GateType=9,
                            TotalDistance=1.5,
                            Elevation=0,
                            Description="",
                        ),
                    ],
                )
            ],
        )

    client, http_client, _store = _client(handler)
    route = client.list_routes()[0]
    assert [segment.id for segment in route.segments] == [SEGMENT_ID, "gate-secret-2"]
    climb = route.segments[0]
    assert climb.name == SEGMENT_NAME
    assert climb.type is RouteSegmentType.CLIMB
    assert climb.distance_km == 5.2
    assert climb.elevation_m == 120.0
    assert climb.description == SEGMENT_DESCRIPTION
    sprint = route.segments[1]
    assert sprint.type is RouteSegmentType.SPRINT
    assert sprint.elevation_m == 0.0
    assert sprint.description is None
    climb_repr = (
        f"RouteSegment(id={SEGMENT_ID!r}, name={SEGMENT_NAME!r}, "
        "type=<RouteSegmentType.CLIMB: 'climb'>)"
    )
    assert repr(climb) == climb_repr
    assert SEGMENT_DESCRIPTION not in repr(climb)
    assert "segments" not in repr(route)
    client.close()
    http_client.close()


def test_list_routes_maps_unknown_segment_type() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[
                _world(
                    [_route(SegmentStructIdsArray=[SEGMENT_ID])],
                    SegmentGates=[_segment(GateType=1)],
                )
            ],
        )

    client, http_client, _store = _client(handler)
    assert client.list_routes()[0].segments[0].type is RouteSegmentType.UNKNOWN
    client.close()
    http_client.close()


def test_same_segment_id_in_two_worlds_is_kept() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[
                _world(
                    [_route(SegmentStructIdsArray=[SEGMENT_ID])],
                    SegmentGates=[_segment()],
                ),
                _world(
                    [_route(Id=18, Name="Second route", SegmentStructIdsArray=[SEGMENT_ID])],
                    WorldName="Other world",
                    SegmentGates=[_segment(GateName="Other climb", Elevation=40)],
                ),
            ],
        )

    client, http_client, _store = _client(handler)
    routes = client.list_routes()
    assert routes[0].segments[0].name == SEGMENT_NAME
    assert routes[1].segments[0].name == "Other climb"
    assert routes[1].segments[0].elevation_m == 40.0
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "world",
    [
        _world([_route()]),
        _world([_route()], SegmentGates=None, Routes=[_route(SegmentStructIdsArray=None)]),
        _world([_route(SegmentStructIdsArray=[])], SegmentGates=[]),
    ],
)
def test_missing_or_empty_segment_lists_mean_no_segments(world: dict[str, object]) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[world])

    client, http_client, _store = _client(handler)
    assert client.list_routes()[0].segments == ()
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        (
            _world(
                [_route(SegmentStructIdsArray=[SEGMENT_ID])],
                SegmentGates=[_segment(GateId="")],
            ),
            "id",
        ),
        (
            _world(
                [_route(SegmentStructIdsArray=[SEGMENT_ID])],
                SegmentGates=[_segment(GateName="   ")],
            ),
            "name",
        ),
        (
            _world(
                [_route(SegmentStructIdsArray=[SEGMENT_ID])],
                SegmentGates=[_segment(GateType="4")],
            ),
            "type",
        ),
        (
            _world(
                [_route(SegmentStructIdsArray=[SEGMENT_ID])],
                SegmentGates=[_segment(TotalDistance=-1)],
            ),
            "distance_km",
        ),
        (
            _world(
                [_route(SegmentStructIdsArray=[SEGMENT_ID])],
                SegmentGates=[_segment(Elevation="10")],
            ),
            "elevation_m",
        ),
        (
            _world(
                [_route(SegmentStructIdsArray=[SEGMENT_ID])],
                SegmentGates=[_segment(Description=1)],
            ),
            "description",
        ),
        (_world([_route()], SegmentGates="bad"), "segments:list_type"),
        (_world([_route(SegmentStructIdsArray="bad")]), "segments:list_type"),
        (_world([_route(SegmentStructIdsArray=[1])], SegmentGates=[_segment()]), "segments.0"),
        (_world([_route()], SegmentGates=["bad"]), "dict_type"),
    ],
)
def test_invalid_segment_field_raises_without_value(payload: object, field: str) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[payload])

    client, http_client, _store = _client(handler)
    with pytest.raises(ResponseError, match=field) as caught:
        client.list_routes()
    text = "".join(traceback.format_exception(caught.type, caught.value, caught.tb))
    assert SEGMENT_NAME not in text
    assert SEGMENT_DESCRIPTION not in text
    assert ROUTE_NAME not in text
    client.close()
    http_client.close()


def test_duplicate_segment_id_in_one_world_keeps_the_first() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[
                _world(
                    [_route(SegmentStructIdsArray=[SEGMENT_ID])],
                    SegmentGates=[
                        _segment(),
                        _segment(GateName="Later climb", Elevation=10),
                    ],
                )
            ],
        )

    client, http_client, _store = _client(handler)
    segment = client.list_routes()[0].segments[0]
    assert segment.name == SEGMENT_NAME
    assert segment.elevation_m == 120.0
    client.close()
    http_client.close()
