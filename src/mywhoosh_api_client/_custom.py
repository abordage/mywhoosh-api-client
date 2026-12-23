"""Parse custom workouts."""

from __future__ import annotations

import json
from dataclasses import dataclass

from mywhoosh_api_client._errors import ResponseError
from mywhoosh_api_client._models import CustomWorkout
from mywhoosh_api_client._payload import checked_envelope, json_object
from mywhoosh_api_client._steps import folded_object
from mywhoosh_api_client._workout_record import WorkoutRecord, parse_workout_record
from mywhoosh_api_client._zip import iter_zip_members

CUSTOM_PATH = "/api/v2/client/custom-workout-upload/0"
_KIND = "custom workout"


@dataclass(frozen=True, slots=True)
class CustomWorkoutRecord:
    """One custom workout: the original JSON object and the parsed model."""

    raw: dict[str, object]
    workout: CustomWorkout


def parse_custom_list(content: bytes) -> tuple[int, str | None]:
    """Return ``workoutCount`` and the ZIP URL. A zero count needs no URL."""
    payload = checked_envelope(json_object(content, _KIND), _KIND)
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ResponseError(f"{_KIND} response is incomplete: data")
    fields = folded_object(data)
    count = fields.get("workoutcount")
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ResponseError(f"{_KIND} response is incomplete: workoutCount")
    if count == 0:
        return 0, None
    url = fields.get("workoutzipurl")
    if not isinstance(url, str) or url == "":
        raise ResponseError(f"{_KIND} response is incomplete: workoutZipUrl")
    return count, url


def parse_custom_archive(payload: bytes, expected: int) -> tuple[CustomWorkout, ...]:
    """Return custom workouts from a ZIP archive."""
    return tuple(item.workout for item in parse_custom_records(payload, expected))


def parse_custom_records(payload: bytes, expected: int) -> tuple[CustomWorkoutRecord, ...]:
    """Return original objects paired with parsed custom workouts."""
    records: list[CustomWorkoutRecord] = []
    seen: set[str] = set()
    for _filename, raw in iter_zip_members(payload, _KIND, _is_custom_workout):
        item = _json_record(raw, f"workouts.{len(records)}")
        parsed = parse_workout_record(
            raw,
            f"workouts.{len(records)}",
            _KIND,
            allow_zero_time=True,
        )
        if parsed.workout_id in seen:
            raise ResponseError(f"{_KIND} archive has a duplicate workout id")
        seen.add(parsed.workout_id)
        records.append(CustomWorkoutRecord(raw=item, workout=_public_workout(parsed)))
    if len(records) != expected:
        raise ResponseError(f"{_KIND} archive workout count does not match")
    return tuple(records)


def custom_workout_from_record(item: dict[str, object]) -> CustomWorkout:
    """Return a public custom workout from one original JSON object."""
    raw = json.dumps(item, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return _public_workout(parse_workout_record(raw, "workout", _KIND, allow_zero_time=True))


def _public_workout(record: WorkoutRecord) -> CustomWorkout:
    return CustomWorkout(
        workout_id=record.workout_id,
        title=record.title,
        description=record.description,
        duration=record.duration,
        tss=record.tss,
        intensity_factor=record.intensity_factor,
        steps=record.steps,
    )


def _json_record(raw: bytes, prefix: str) -> dict[str, object]:
    try:
        item = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ResponseError(f"{_KIND} response is incomplete: {prefix}") from None
    if not isinstance(item, dict):
        raise ResponseError(f"{_KIND} response is incomplete: {prefix}")
    return item


def _is_custom_workout(filename: str) -> bool:
    return filename.lower().endswith(".json")
