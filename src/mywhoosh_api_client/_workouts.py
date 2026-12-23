"""Parse the ready-made workout catalog."""

from __future__ import annotations

import re
from datetime import timedelta

from mywhoosh_api_client._errors import ResponseError
from mywhoosh_api_client._models import Workout
from mywhoosh_api_client._payload import (
    checked_envelope,
    json_object,
    optional_text,
    optional_tss,
)
from mywhoosh_api_client._steps import folded_object, parse_steps
from mywhoosh_api_client._zip import read_zip_members

LIBRARY_PATH = "/http-service/v1/game/game-title-data"
_CATEGORY_PREFIX = "Workouts/Categories/"
_CATEGORY_SUFFIX = re.compile(r"^(.*)_Category_[0-9]+$")


def parse_library_zip_url(content: bytes) -> str:
    """Return the catalog ZIP URL. Other response keys are ignored."""
    payload = json_object(content, "library")
    url = _zip_url(payload)
    if url is None:
        data = payload.get("data")
        if isinstance(data, dict):
            url = _zip_url(data)
    if url is None:
        checked_envelope(payload, "library")
        raise ResponseError("library response is incomplete: MyWhooshWorkoutsZipURL")
    return url


def parse_workout_catalog(payload: bytes) -> tuple[Workout, ...]:
    """Return catalog workouts from a ZIP archive."""
    workouts: list[Workout] = []
    seen: set[str] = set()
    for filename, raw in read_zip_members(payload, "library"):
        category = _category_name(filename)
        if category is None:
            continue
        workout = _parse_workout(raw, category, len(workouts))
        if workout.workout_id in seen:
            raise ResponseError("library archive has a duplicate workout id")
        seen.add(workout.workout_id)
        workouts.append(workout)
    if not workouts:
        raise ResponseError("library archive has no workouts")
    return tuple(workouts)


def _zip_url(payload: dict[str, object]) -> str | None:
    value = payload.get("MyWhooshWorkoutsZipURL")
    if isinstance(value, str) and value != "":
        return value
    return None


def _category_name(filename: str) -> str | None:
    if filename.endswith("/") or not filename.lower().endswith(".json"):
        return None
    if not filename.startswith(_CATEGORY_PREFIX):
        return None
    rest = filename[len(_CATEGORY_PREFIX) :]
    parts = rest.split("/")
    if len(parts) != 2 or parts[0] == "" or parts[1] == "":
        return None
    matched = _CATEGORY_SUFFIX.fullmatch(parts[0])
    if matched is None:
        return parts[0]
    if matched.group(1) == "":
        raise ResponseError("library archive has an invalid category path")
    return matched.group(1)


def _parse_workout(raw: bytes, category: str, index: int) -> Workout:
    prefix = f"workouts.{index}"
    item = folded_object(json_object(raw, prefix))
    workout_id = _workout_id(item.get("id"), f"{prefix}.workout_id")
    title = optional_text(item.get("name"), f"{prefix}.title", "library")
    if title is None or title.strip() == "":
        raise ResponseError(f"library response is incomplete: {prefix}.title")
    description = optional_text(item.get("description"), f"{prefix}.description", "library")
    seconds = _time_seconds(item.get("time"), f"{prefix}.duration")
    tss = optional_tss(item.get("tss"), f"{prefix}.tss", "library")
    intensity = optional_tss(item.get("if"), f"{prefix}.intensity_factor", "library")
    try:
        duration = timedelta(seconds=seconds)
    except OverflowError:
        raise ResponseError(f"library response is incomplete: {prefix}.duration") from None
    return Workout(
        workout_id=workout_id,
        title=title,
        description=description,
        duration=duration,
        tss=tss,
        category=category,
        intensity_factor=intensity,
        steps=parse_steps(item, prefix, "library"),
    )


def _workout_id(value: object, field: str) -> str:
    if isinstance(value, bool) or value is None:
        raise ResponseError(f"library response is incomplete: {field}")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and value != "" and value.strip() == value:
        return value
    raise ResponseError(f"library response is incomplete: {field}")


def _time_seconds(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ResponseError(f"library response is incomplete: {field}")
    return value
