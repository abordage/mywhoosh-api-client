"""Parse custom workouts."""

from __future__ import annotations

from datetime import timedelta

from mywhoosh_api_client._errors import ResponseError
from mywhoosh_api_client._models import CustomWorkout
from mywhoosh_api_client._payload import (
    checked_envelope,
    json_object,
    optional_text,
    optional_tss,
)
from mywhoosh_api_client._steps import folded_object, parse_steps
from mywhoosh_api_client._zip import read_zip_members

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
    for filename, raw in read_zip_members(payload, _KIND):
        if not filename.lower().endswith(".json"):
            continue
        workout = _parse_workout(raw, len(workouts))
        if workout.workout_id in seen:
            raise ResponseError(f"{_KIND} archive has a duplicate workout id")
        seen.add(workout.workout_id)
        workouts.append(workout)
    if len(workouts) != expected:
        raise ResponseError(f"{_KIND} archive workout count does not match")
    return tuple(workouts)


def _parse_workout(raw: bytes, index: int) -> CustomWorkout:
    prefix = f"workouts.{index}"
    item = folded_object(json_object(raw, prefix))
    workout_id = _workout_id(item.get("id"), f"{prefix}.workout_id")
    title = optional_text(item.get("name"), f"{prefix}.title", _KIND)
    if title is None or title.strip() == "":
        raise ResponseError(f"{_KIND} response is incomplete: {prefix}.title")
    description = optional_text(item.get("description"), f"{prefix}.description", _KIND)
    seconds = _time_seconds(item.get("time"), f"{prefix}.duration")
    tss = optional_tss(item.get("tss"), f"{prefix}.tss", _KIND)
    intensity = optional_tss(item.get("if"), f"{prefix}.intensity_factor", _KIND)
    try:
        duration = timedelta(seconds=seconds)
    except OverflowError:
        raise ResponseError(f"{_KIND} response is incomplete: {prefix}.duration") from None
    return CustomWorkout(
        workout_id=workout_id,
        title=title,
        description=description,
        duration=duration,
        tss=tss,
        intensity_factor=intensity,
        steps=parse_steps(item, prefix, _KIND),
    )


def _workout_id(value: object, field: str) -> str:
    if isinstance(value, bool) or value is None:
        raise ResponseError(f"{_KIND} response is incomplete: {field}")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and value != "" and value.strip() == value:
        return value
    raise ResponseError(f"{_KIND} response is incomplete: {field}")


def _time_seconds(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ResponseError(f"{_KIND} response is incomplete: {field}")
    return value
