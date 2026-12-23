"""Parse the ready-made workout catalog."""

from __future__ import annotations

import re

from mywhoosh_api_client._errors import ResponseError
from mywhoosh_api_client._models import Workout
from mywhoosh_api_client._payload import checked_envelope, json_object
from mywhoosh_api_client._workout_record import parse_workout_record
from mywhoosh_api_client._zip import iter_zip_members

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
    for filename, raw in iter_zip_members(payload, "library", _is_catalog_workout):
        category = _category_name(filename)
        if category is None:
            continue
        record = parse_workout_record(
            raw,
            f"workouts.{len(workouts)}",
            "library",
            allow_zero_time=False,
        )
        if record.workout_id in seen:
            raise ResponseError("library archive has a duplicate workout id")
        seen.add(record.workout_id)
        workouts.append(
            Workout(
                workout_id=record.workout_id,
                title=record.title,
                description=record.description,
                duration=record.duration,
                tss=record.tss,
                category=category,
                intensity_factor=record.intensity_factor,
                steps=record.steps,
            )
        )
    if not workouts:
        raise ResponseError("library archive has no workouts")
    return tuple(workouts)


def _zip_url(payload: dict[str, object]) -> str | None:
    value = payload.get("MyWhooshWorkoutsZipURL")
    if isinstance(value, str) and value != "":
        return value
    return None


def _is_catalog_workout(filename: str) -> bool:
    return _category_name(filename) is not None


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
