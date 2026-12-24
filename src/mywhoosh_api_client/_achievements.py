"""Parse the achievement catalog and the account progress list."""

from __future__ import annotations

from dataclasses import dataclass

from mywhoosh_api_client._errors import ResponseError
from mywhoosh_api_client._models import Achievement, AchievementCategory
from mywhoosh_api_client._payload import checked_envelope, finite_number, json_object

CHALLENGES_PATH = "/http-service/v1/game/challenges"
PROGRESS_PATH = "/http-service/v1/achievement-trophies/player-achievement"
SPORT_TYPE = "Cycling"
_MAP_COMPLETION = "MapCompletion"
_TIME = "Time"
_CATEGORIES = {
    "General": AchievementCategory.GENERAL,
    "World": AchievementCategory.WORLD,
    "Arcade": AchievementCategory.ARCADE,
}


@dataclass(frozen=True, slots=True)
class _CatalogItem:
    id: str
    name: str
    description: str | None
    category: AchievementCategory
    goal: float
    route_id: str | None
    achievement_type: str | None
    accumulative: bool


@dataclass(frozen=True, slots=True)
class _ProgressItem:
    progress: float
    completed: bool


def parse_achievement_catalog(content: bytes) -> None:
    """Parse the achievement catalog. The catalog bytes are not returned."""
    _parse_catalog(content)


def parse_achievements(catalog: bytes, progress: bytes) -> tuple[Achievement, ...]:
    """Return achievements in catalog order, with progress attached by id."""
    items = _parse_catalog(catalog)
    records = _parse_progress(progress)
    parsed: list[Achievement] = []
    for item in items:
        record = records.get(item.id)
        completed = False if record is None else record.completed
        raw_progress = None if record is None else record.progress
        parsed.append(
            Achievement(
                id=item.id,
                name=item.name,
                description=item.description,
                category=item.category,
                goal=item.goal,
                progress=_progress_in_goal_units(
                    raw_progress,
                    achievement_type=item.achievement_type,
                    accumulative=item.accumulative,
                    completed=completed,
                ),
                completed=completed,
                route_id=item.route_id,
            )
        )
    return tuple(parsed)


def _progress_in_goal_units(
    progress: float | None,
    *,
    achievement_type: str | None,
    accumulative: bool,
    completed: bool,
) -> float | None:
    """Return progress in the same unit as the goal.

    An accumulative Time achievement sends the goal in minutes and the
    incomplete progress in seconds. Completed progress already equals the
    goal, so it is already in minutes.
    """
    if progress is None:
        return None
    if achievement_type == _TIME and accumulative and not completed:
        return progress / 60
    return progress


def _parse_catalog(content: bytes) -> tuple[_CatalogItem, ...]:
    payload = checked_envelope(json_object(content, "achievements"), "achievements")
    totals = payload.get("TotalAchievements")
    if not isinstance(totals, dict):
        raise ResponseError("achievements response is incomplete: TotalAchievements:dict_type")
    parsed: list[_CatalogItem] = []
    seen: set[str] = set()
    for section, items in totals.items():
        prefix = f"TotalAchievements.{section}"
        if not isinstance(items, list):
            raise ResponseError(f"achievements response is incomplete: {prefix}:list_type")
        for index, item in enumerate(items):
            catalog_item = _parse_catalog_item(item, f"{prefix}.{index}")
            if catalog_item.id in seen:
                continue
            seen.add(catalog_item.id)
            parsed.append(catalog_item)
    return tuple(parsed)


def _parse_catalog_item(item: object, prefix: str) -> _CatalogItem:
    if not isinstance(item, dict):
        raise ResponseError(f"achievements response is incomplete: {prefix}:dict_type")
    achievement_type = _optional_text(item.get("type"), f"{prefix}.type")
    return _CatalogItem(
        id=_required_id(item.get("id"), f"{prefix}.id", "achievements"),
        name=_required_name(item.get("name"), f"{prefix}.name"),
        description=_optional_stripped(item.get("description"), f"{prefix}.description"),
        category=_category(item.get("categoryId"), achievement_type, f"{prefix}.category"),
        goal=_required_number(item.get("amount"), f"{prefix}.goal"),
        route_id=_optional_id(item.get("routeId"), f"{prefix}.route_id", "achievements"),
        achievement_type=achievement_type,
        accumulative=_optional_bool(item.get("isAccumulative"), f"{prefix}.isAccumulative"),
    )


def _parse_progress(content: bytes) -> dict[str, _ProgressItem]:
    payload = checked_envelope(json_object(content, "achievement progress"), "achievement progress")
    items = payload.get("achievementProgressArr")
    if not isinstance(items, list):
        raise ResponseError(
            "achievement progress response is incomplete: achievementProgressArr:list_type"
        )
    records: dict[str, _ProgressItem] = {}
    for index, item in enumerate(items):
        prefix = f"achievementProgressArr.{index}"
        if not isinstance(item, dict):
            raise ResponseError(f"achievement progress response is incomplete: {prefix}:dict_type")
        achievement_id = _required_id(
            item.get("achievementId"), f"{prefix}.id", "achievement progress"
        )
        if achievement_id in records:
            continue
        records[achievement_id] = _ProgressItem(
            progress=_required_progress_number(
                item.get("achievementProgress"), f"{prefix}.progress"
            ),
            completed=_required_bool(item.get("isComplete"), f"{prefix}.completed"),
        )
    return records


def _category(
    category_id: object,
    achievement_type: str | None,
    field: str,
) -> AchievementCategory:
    if achievement_type == _MAP_COMPLETION:
        if category_id is not None and not isinstance(category_id, str):
            raise ResponseError(f"achievements response is incomplete: {field}")
        return AchievementCategory.WORLD
    if category_id is None or category_id == "":
        return AchievementCategory.UNKNOWN
    if not isinstance(category_id, str):
        raise ResponseError(f"achievements response is incomplete: {field}")
    mapped = _CATEGORIES.get(category_id)
    if mapped is not None:
        return mapped
    return AchievementCategory.UNKNOWN


def _required_id(value: object, field: str, kind: str) -> str:
    if isinstance(value, bool):
        raise ResponseError(f"{kind} response is incomplete: {field}")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and value != "":
        return value
    raise ResponseError(f"{kind} response is incomplete: {field}")


def _optional_id(value: object, field: str, kind: str) -> str | None:
    if value is None or value == "":
        return None
    return _required_id(value, field, kind)


def _required_name(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise ResponseError(f"achievements response is incomplete: {field}")
    name = value.strip()
    if name == "":
        raise ResponseError(f"achievements response is incomplete: {field}")
    return name


def _optional_stripped(value: object, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ResponseError(f"achievements response is incomplete: {field}")
    text = value.strip()
    if text == "":
        return None
    return text


def _optional_text(value: object, field: str) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ResponseError(f"achievements response is incomplete: {field}")
    return value


def _required_number(value: object, field: str) -> float:
    number = finite_number(value)
    if number is None:
        raise ResponseError(f"achievements response is incomplete: {field}")
    return number


def _required_progress_number(value: object, field: str) -> float:
    number = finite_number(value)
    if number is None:
        raise ResponseError(f"achievement progress response is incomplete: {field}")
    return number


def _required_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise ResponseError(f"achievement progress response is incomplete: {field}")
    return value


def _optional_bool(value: object, field: str) -> bool:
    if value is None:
        return False
    if not isinstance(value, bool):
        raise ResponseError(f"achievements response is incomplete: {field}")
    return value
