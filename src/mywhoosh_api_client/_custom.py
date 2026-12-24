"""Parse custom workouts."""

from __future__ import annotations

import json
from dataclasses import dataclass

from mywhoosh_api_client._errors import ResponseError
from mywhoosh_api_client._models import CustomWorkout
from mywhoosh_api_client._payload import checked_envelope, json_object
from mywhoosh_api_client._workout_record import WorkoutRecord, parse_workout_record

CUSTOM_PATH = "/api/v2/workout-builder/my-workouts/0"
CUSTOM_ENVIRONMENT = "E_Outside"
CUSTOM_SCHEDULED_DATE = ""
CUSTOM_ASSOCIATION_ID = 0
_KIND = "custom workout"
_DROP_FIELDS = ("WorkoutId", "UserId", "_id", "createdAt", "updatedAt")


@dataclass(frozen=True, slots=True)
class CustomWorkoutRecord:
    """One custom workout: the original JSON object and the parsed model."""

    raw: dict[str, object]
    workout: CustomWorkout


def parse_custom_records(content: bytes) -> tuple[CustomWorkoutRecord, ...]:
    """Return original objects paired with parsed custom workouts."""
    payload = checked_envelope(json_object(content, _KIND), _KIND)
    data = payload.get("data")
    if not isinstance(data, list):
        raise ResponseError(f"{_KIND} response is incomplete: data")
    records: list[CustomWorkoutRecord] = []
    seen: set[str] = set()
    for index, item in enumerate(data):
        prefix = f"workouts.{index}"
        if not isinstance(item, dict):
            raise ResponseError(f"{_KIND} response is incomplete: {prefix}")
        raw = custom_record_from_list_item(item, prefix)
        encoded = json.dumps(raw, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
        parsed = parse_workout_record(
            encoded,
            prefix,
            _KIND,
            allow_zero_time=True,
        )
        if parsed.workout_id in seen:
            raise ResponseError(f"{_KIND} response has a duplicate workout id")
        seen.add(parsed.workout_id)
        records.append(CustomWorkoutRecord(raw=raw, workout=_public_workout(parsed)))
    return tuple(records)


def custom_record_from_list_item(
    item: dict[str, object],
    prefix: str = "workout",
) -> dict[str, object]:
    """Return one list record in the form used for a later write."""
    raw = dict(item)
    workout_id = _take_field(raw, "WorkoutId")
    if workout_id is _MISSING:
        raise ResponseError(f"{_KIND} response is incomplete: {prefix}.WorkoutId")
    _require_workout_id(workout_id, f"{prefix}.WorkoutId")
    raw["Id"] = workout_id
    for name in _DROP_FIELDS:
        _drop_field(raw, name)
    if not _has_field(raw, "Environment"):
        raw["Environment"] = CUSTOM_ENVIRONMENT
    if not _has_field(raw, "ScheduledDate"):
        raw["ScheduledDate"] = CUSTOM_SCHEDULED_DATE
    if not _has_field(raw, "WokoutAssociationId"):
        raw["WokoutAssociationId"] = CUSTOM_ASSOCIATION_ID
    return raw


def custom_workout_from_record(item: dict[str, object]) -> CustomWorkout:
    """Return a public custom workout from one original JSON object."""
    raw = json.dumps(item, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return _public_workout(parse_workout_record(raw, "workout", _KIND, allow_zero_time=True))


def _public_workout(record: WorkoutRecord) -> CustomWorkout:
    return CustomWorkout(
        id=record.workout_id,
        title=record.title,
        description=record.description,
        duration=record.duration,
        tss=record.tss,
        intensity_factor=record.intensity_factor,
        steps=record.steps,
    )


_MISSING = object()


def _take_field(item: dict[str, object], name: str) -> object:
    folded = name.casefold()
    for key in item:
        if str(key).casefold() == folded:
            return item[key]
    return _MISSING


def _drop_field(item: dict[str, object], name: str) -> None:
    folded = name.casefold()
    for key in list(item):
        if str(key).casefold() == folded:
            del item[key]


def _has_field(item: dict[str, object], name: str) -> bool:
    folded = name.casefold()
    return any(str(key).casefold() == folded for key in item)


def _require_workout_id(value: object, field: str) -> None:
    if isinstance(value, bool) or value is None:
        raise ResponseError(f"{_KIND} response is incomplete: {field}")
    if isinstance(value, int):
        return
    if isinstance(value, str) and value != "" and value.strip() == value:
        return
    raise ResponseError(f"{_KIND} response is incomplete: {field}")
