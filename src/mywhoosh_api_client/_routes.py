"""Parse the free-ride route catalog."""

from __future__ import annotations

import json

from mywhoosh_api_client._errors import ResponseError
from mywhoosh_api_client._models import Route, RouteSegment, RouteSegmentType, RouteType
from mywhoosh_api_client._payload import checked_envelope, finite_number, optional_text

ROUTES_PATH = "/http-service/v1/free-ride/routes"
_ROUTE_TYPES = {
    "E_Circuit": RouteType.CIRCUIT,
    "E_Sprint": RouteType.SPRINT,
    "E_SprintWithLoop": RouteType.SPRINT_WITH_LOOP,
}
_SEGMENT_TYPES = {
    4: RouteSegmentType.CLIMB,
    9: RouteSegmentType.SPRINT,
}


def parse_routes(content: bytes) -> tuple[Route, ...]:
    """Return routes from a world list, keeping the server order."""
    payload: object | None = None
    invalid = False
    try:
        payload = json.loads(content)
    except (ValueError, RecursionError):
        invalid = True
    if invalid:
        raise ResponseError("routes response is not JSON") from None
    if isinstance(payload, dict):
        checked_envelope(payload, "routes")
    if not isinstance(payload, list):
        raise ResponseError("routes response is not a list")
    routes: list[Route] = []
    seen: set[str] = set()
    for world_index, world in enumerate(payload):
        routes.extend(_parse_world(world, world_index, seen))
    return tuple(routes)


def _parse_world(world: object, world_index: int, seen: set[str]) -> list[Route]:
    prefix = f"worlds.{world_index}"
    if not isinstance(world, dict):
        raise ResponseError(f"routes response is incomplete: {prefix}:dict_type")
    world_name = _required_text(world.get("WorldName"), f"{prefix}.world")
    items = world.get("Routes")
    if not isinstance(items, list):
        raise ResponseError(f"routes response is incomplete: {prefix}.routes:list_type")
    gates = _parse_gates(world.get("SegmentGates"), f"{prefix}.segments")
    parsed: list[Route] = []
    for route_index, item in enumerate(items):
        route = _parse_route(item, f"{prefix}.routes.{route_index}", world_name, gates)
        if route.id in seen:
            raise ResponseError("routes response has a duplicate route id")
        seen.add(route.id)
        parsed.append(route)
    return parsed


def _parse_gates(value: object, prefix: str) -> dict[str, RouteSegment]:
    if value is None:
        return {}
    if not isinstance(value, list):
        raise ResponseError(f"routes response is incomplete: {prefix}:list_type")
    gates: dict[str, RouteSegment] = {}
    for index, item in enumerate(value):
        segment = _parse_segment(item, f"{prefix}.{index}")
        if segment.id in gates:
            raise ResponseError("routes response has a duplicate segment id")
        gates[segment.id] = segment
    return gates


def _parse_segment(item: object, prefix: str) -> RouteSegment:
    if not isinstance(item, dict):
        raise ResponseError(f"routes response is incomplete: {prefix}:dict_type")
    return RouteSegment(
        id=_required_text(item.get("GateId"), f"{prefix}.id"),
        name=_segment_name(item.get("GateName"), f"{prefix}.name"),
        type=_segment_type(item.get("GateType"), f"{prefix}.type"),
        distance_km=_required_number(item.get("TotalDistance"), f"{prefix}.distance_km"),
        elevation_m=_required_number(item.get("Elevation"), f"{prefix}.elevation_m"),
        description=optional_text(item.get("Description"), f"{prefix}.description", "routes"),
    )


def _parse_route(
    item: object,
    prefix: str,
    world: str,
    gates: dict[str, RouteSegment],
) -> Route:
    if not isinstance(item, dict):
        raise ResponseError(f"routes response is incomplete: {prefix}:dict_type")
    return Route(
        id=_route_id(item.get("Id"), f"{prefix}.id"),
        name=_required_text(item.get("Name"), f"{prefix}.name"),
        world=world,
        distance_km=_required_number(item.get("Km"), f"{prefix}.distance_km"),
        elevation_m=_required_number(item.get("Elevation"), f"{prefix}.elevation_m"),
        difficulty=_required_int(item.get("Difficulty"), f"{prefix}.difficulty"),
        type=_route_type(item.get("RouteType"), f"{prefix}.type"),
        description=optional_text(item.get("Description"), f"{prefix}.description", "routes"),
        available_for_free_ride=_required_bool(
            item.get("bIsAvailableForFreeRide"),
            f"{prefix}.available_for_free_ride",
        ),
        segments=_route_segments(item.get("SegmentStructIdsArray"), f"{prefix}.segments", gates),
    )


def _route_segments(
    value: object,
    prefix: str,
    gates: dict[str, RouteSegment],
) -> tuple[RouteSegment, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ResponseError(f"routes response is incomplete: {prefix}:list_type")
    parsed: list[RouteSegment] = []
    for index, item in enumerate(value):
        segment_id = _required_text(item, f"{prefix}.{index}")
        segment = gates.get(segment_id)
        if segment is None:
            continue
        parsed.append(segment)
    return tuple(parsed)


def _route_id(value: object, field: str) -> str:
    if isinstance(value, bool):
        raise ResponseError(f"routes response is incomplete: {field}")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and value != "":
        return value
    raise ResponseError(f"routes response is incomplete: {field}")


def _required_text(value: object, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise ResponseError(f"routes response is incomplete: {field}")
    return value


def _segment_name(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise ResponseError(f"routes response is incomplete: {field}")
    name = value.strip()
    if name == "":
        raise ResponseError(f"routes response is incomplete: {field}")
    return name


def _required_number(value: object, field: str) -> float:
    number = finite_number(value)
    if number is None:
        raise ResponseError(f"routes response is incomplete: {field}")
    return number


def _required_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ResponseError(f"routes response is incomplete: {field}")
    return value


def _required_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise ResponseError(f"routes response is incomplete: {field}")
    return value


def _route_type(value: object, field: str) -> RouteType:
    if not isinstance(value, str) or value == "":
        raise ResponseError(f"routes response is incomplete: {field}")
    mapped = _ROUTE_TYPES.get(value)
    if mapped is not None:
        return mapped
    return RouteType.UNKNOWN


def _segment_type(value: object, field: str) -> RouteSegmentType:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ResponseError(f"routes response is incomplete: {field}")
    mapped = _SEGMENT_TYPES.get(value)
    if mapped is not None:
        return mapped
    return RouteSegmentType.UNKNOWN
