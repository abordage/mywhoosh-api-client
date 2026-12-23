"""Shared workout record fields for catalog and custom workouts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

from mywhoosh_api_client._errors import ResponseError
from mywhoosh_api_client._payload import json_object, optional_number, optional_text
from mywhoosh_api_client._steps import folded_object, parse_steps

if TYPE_CHECKING:
    from mywhoosh_api_client._models import WorkoutStep


@dataclass(frozen=True, slots=True)
class WorkoutRecord:
    """Shared fields parsed from one catalog or custom workout object."""

    workout_id: str
    title: str
    description: str | None
    duration: timedelta
    tss: float | None
    intensity_factor: float | None
    steps: tuple[WorkoutStep, ...]


def parse_workout_record(
    raw: bytes,
    prefix: str,
    kind: str,
    *,
    allow_zero_time: bool,
) -> WorkoutRecord:
    """Return shared workout fields. ``allow_zero_time`` is for unfinished custom workouts."""
    item = folded_object(json_object(raw, prefix))
    workout_id = _workout_id(item.get("id"), f"{prefix}.workout_id", kind)
    title = optional_text(item.get("name"), f"{prefix}.title", kind)
    if title is None or title.strip() == "":
        raise ResponseError(f"{kind} response is incomplete: {prefix}.title")
    description = optional_text(item.get("description"), f"{prefix}.description", kind)
    seconds = _time_seconds(
        item.get("time"),
        f"{prefix}.duration",
        kind,
        allow_zero=allow_zero_time,
    )
    tss = optional_number(item.get("tss"), f"{prefix}.tss", kind)
    intensity = optional_number(item.get("if"), f"{prefix}.intensity_factor", kind)
    try:
        duration = timedelta(seconds=seconds)
    except OverflowError:
        raise ResponseError(f"{kind} response is incomplete: {prefix}.duration") from None
    return WorkoutRecord(
        workout_id=workout_id,
        title=title,
        description=description,
        duration=duration,
        tss=tss,
        intensity_factor=intensity,
        steps=parse_steps(item, prefix, kind),
    )


def _workout_id(value: object, field: str, kind: str) -> str:
    if isinstance(value, bool) or value is None:
        raise ResponseError(f"{kind} response is incomplete: {field}")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and value != "" and value.strip() == value:
        return value
    raise ResponseError(f"{kind} response is incomplete: {field}")


def _time_seconds(value: object, field: str, kind: str, *, allow_zero: bool) -> int:
    minimum = 0 if allow_zero else 1
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ResponseError(f"{kind} response is incomplete: {field}")
    return value
