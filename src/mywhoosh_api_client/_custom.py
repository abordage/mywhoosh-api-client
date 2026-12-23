"""Parse custom workouts."""

from __future__ import annotations

from mywhoosh_api_client._errors import ResponseError
from mywhoosh_api_client._models import CustomWorkout
from mywhoosh_api_client._payload import checked_envelope, json_object
from mywhoosh_api_client._steps import folded_object
from mywhoosh_api_client._workout_record import parse_workout_record
from mywhoosh_api_client._zip import iter_zip_members

CUSTOM_PATH = "/api/v2/client/custom-workout-upload/0"
_KIND = "custom workout"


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
    workouts: list[CustomWorkout] = []
    seen: set[str] = set()
    for _filename, raw in iter_zip_members(payload, _KIND, _is_custom_workout):
        record = parse_workout_record(
            raw,
            f"workouts.{len(workouts)}",
            _KIND,
            allow_zero_time=True,
        )
        if record.workout_id in seen:
            raise ResponseError(f"{_KIND} archive has a duplicate workout id")
        seen.add(record.workout_id)
        workouts.append(
            CustomWorkout(
                workout_id=record.workout_id,
                title=record.title,
                description=record.description,
                duration=record.duration,
                tss=record.tss,
                intensity_factor=record.intensity_factor,
                steps=record.steps,
            )
        )
    if len(workouts) != expected:
        raise ResponseError(f"{_KIND} archive workout count does not match")
    return tuple(workouts)


def _is_custom_workout(filename: str) -> bool:
    return filename.lower().endswith(".json")
