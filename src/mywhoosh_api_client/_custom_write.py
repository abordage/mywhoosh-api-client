"""Validate, encode and update custom workouts."""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from datetime import timedelta

from mywhoosh_api_client._custom import (
    CUSTOM_ASSOCIATION_ID,
    CUSTOM_ENVIRONMENT,
    CUSTOM_SCHEDULED_DATE,
    CustomWorkoutRecord,
    custom_workout_from_record,
)
from mywhoosh_api_client._errors import (
    AuthenticationError,
    RequestRefusedError,
    ResponseError,
    TokenRejectedError,
)
from mywhoosh_api_client._models import CustomWorkout, WorkoutStep, WorkoutStepType
from mywhoosh_api_client._payload import checked_write_envelope, int_code, write_json_object

CUSTOM_WRITE_PATH = "/api/v2/client/custom-workout-upload"
CUSTOM_DELETE_PREFIX = "/api/v2/client/custom-workout-upload/0"
MAX_CUSTOM_WORKOUT_ID = 2**31
_KIND = "custom workout"
_STEP_TYPE_WIRE = {
    WorkoutStepType.WARM_UP: "E_WarmUp",
    WorkoutStepType.STEADY: "E_Normal",
    WorkoutStepType.COOL_DOWN: "E_CoolDown",
    WorkoutStepType.FREE_RIDE: "E_FreeRide",
}


def require_custom_steps(steps: object) -> tuple[WorkoutStep, ...]:
    """Return checked steps or raise ``ValueError`` before any request."""
    if isinstance(steps, str | bytes) or not isinstance(steps, Sequence):
        raise ValueError("steps must be a sequence of workout steps")
    if len(steps) == 0:
        raise ValueError("steps must contain at least one step")
    checked: list[WorkoutStep] = []
    for index, step in enumerate(steps, start=1):
        if not isinstance(step, WorkoutStep):
            raise ValueError(f"step {index} must be a workout step")
        _require_step(step, index)
        checked.append(step)
    _metrics(checked)
    return tuple(checked)


def require_custom_title(value: object) -> str:
    """Return a non-empty title."""
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError("title must be a non-empty string")
    _require_utf8("title", value)
    return value


def require_custom_description(value: object) -> str | None:
    """Return a description string or ``None``."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("description must be a string or None")
    _require_utf8("description", value)
    return value


def next_custom_workout_id(existing: set[int], issued: set[int], now: int) -> int:
    """Return an unused identifier from the current Unix time."""
    candidate = now
    blocked = existing | issued
    while candidate in blocked or candidate <= 0 or candidate >= MAX_CUSTOM_WORKOUT_ID:
        candidate += 1
        if candidate >= MAX_CUSTOM_WORKOUT_ID:
            candidate = 1
    return candidate


def existing_custom_ids(records: Sequence[CustomWorkoutRecord]) -> set[int]:
    """Return numeric identifiers already present in the list."""
    found: set[int] = set()
    for item in records:
        workout_id = item.workout.id
        if workout_id.isdigit():
            found.add(int(workout_id))
    return found


def build_custom_workout(
    workout_id: int,
    *,
    title: str,
    description: str | None,
    steps: Sequence[WorkoutStep],
) -> dict[str, object]:
    """Return one custom workout object ready to send."""
    encoded = [_encode_step(step, index) for index, step in enumerate(steps, start=1)]
    total, intensity, tss = _metrics(steps)
    return {
        "Id": workout_id,
        "Name": title,
        "Description": "" if description is None else description,
        "Mode": "E_Ride",
        "ERGMode": "E_OFF",
        "IsRecovery": False,
        "Environment": CUSTOM_ENVIRONMENT,
        "IsIntervals": False,
        "FTPMode": "E_NoFTP",
        "IsTT": False,
        "IsTSS": False,
        "IsIF": False,
        "FTPMultiplier": 1,
        "StressPoint": 0,
        "Time": total,
        "CustomTagDescription": "2",
        "CategoryId": 7,
        "SubcategoryId": 1,
        "Type": "E_Normal",
        "DisplayType": "E_byWatts",
        "StepCount": len(encoded),
        "IsFavorite": False,
        "CompletedCount": 0,
        "WorkoutStepsArray": encoded,
        "AuthorName": "",
        "WorkoutSteps": {str(step["Id"]): dict(step) for step in encoded},
        "WorkoutstepsTMap": [],
        "WokoutAssociationId": CUSTOM_ASSOCIATION_ID,
        "IF": intensity,
        "TSS": tss,
        "KJ": 0,
        "IsVODAvailable": False,
        "ScheduledDate": CUSTOM_SCHEDULED_DATE,
    }


def custom_write_body(workout: dict[str, object]) -> dict[str, object]:
    """Return the POST body. ``SportsModeType`` stays outside the workout."""
    payload = dict(workout)
    _drop_sports_mode(payload)
    return {"SportsModeType": 0, "WorkoutsData": [payload]}


def apply_custom_update(
    original: dict[str, object],
    *,
    title: str | None,
    description: str | None,
    steps: Sequence[WorkoutStep] | None,
) -> dict[str, object]:
    """Return a copy of the original workout with only the given fields changed."""
    updated = json.loads(json.dumps(original))
    if not isinstance(updated, dict):
        raise ResponseError(f"{_KIND} response is incomplete: workout")
    _drop_sports_mode(updated)
    if title is not None:
        _set_field(updated, "Name", title)
    if description is not None:
        _set_field(updated, "Description", description)
    if steps is not None:
        encoded = [_encode_step(step, index) for index, step in enumerate(steps, start=1)]
        total, intensity, tss = _metrics(steps)
        _set_field(updated, "WorkoutStepsArray", encoded)
        _set_field(updated, "WorkoutSteps", {str(step["Id"]): dict(step) for step in encoded})
        if _has_field(updated, "WorkoutStepsTMap"):
            _set_field(updated, "WorkoutStepsTMap", [])
        _set_field(updated, "Time", total)
        _set_field(updated, "StepCount", len(encoded))
        _set_field(updated, "IF", intensity)
        _set_field(updated, "TSS", tss)
    return updated


def sent_custom_workout(workout: dict[str, object]) -> CustomWorkout:
    """Return the public workout in the form that was sent."""
    return custom_workout_from_record(workout)


def parse_custom_write(content: bytes) -> None:
    """Reject a failed custom workout write envelope."""
    checked_write_envelope(write_json_object(content, _KIND), _KIND)


def parse_custom_delete(content: bytes) -> None:
    """Reject a failed custom workout delete envelope.

    Body code 401 still means the token was rejected. ``error`` equal to
    ``true`` is an explicit refusal for any ``status`` or ``code``. Plan
    names in ``data`` or ``message`` stay out of the error text.
    """
    payload = write_json_object(content, _KIND)
    if int_code(payload) == 401:
        raise TokenRejectedError(AuthenticationError("token was rejected")) from None
    if payload.get("error") is True:
        raise RequestRefusedError(f"{_KIND} delete was refused", code=int_code(payload))
    checked_write_envelope(payload, _KIND)


def find_custom_record(
    records: Sequence[CustomWorkoutRecord],
    workout_id: str,
) -> dict[str, object] | None:
    """Return the original record with this identifier, if it is present."""
    for item in records:
        if item.workout.id == workout_id:
            return item.raw
    return None


def custom_delete_path(workout_id: str) -> str:
    """Return the delete path for one custom workout."""
    return f"{CUSTOM_DELETE_PREFIX}/{workout_id}"


def _require_step(step: WorkoutStep, index: int) -> None:
    if step.step_type is WorkoutStepType.UNKNOWN:
        raise ValueError(f"step {index} step_type is not accepted")
    seconds = _whole_seconds(step.duration, f"step {index} duration")
    if seconds <= 0:
        raise ValueError(f"step {index} duration must be whole seconds greater than zero")
    _require_powers(step, index)
    if step.cadence_rpm is not None and step.cadence_rpm <= 0:
        raise ValueError(f"step {index} cadence_rpm must be an integer greater than zero")
    for message_index, message in enumerate(step.messages, start=1):
        if message.text == "":
            raise ValueError(f"step {index} message {message_index} text must not be empty")
        _require_utf8(f"step {index} message {message_index} text", message.text)
        offset = _whole_seconds(message.offset, f"step {index} message {message_index} offset")
        if offset < 0 or offset > seconds:
            raise ValueError(
                f"step {index} message {message_index} offset must be whole seconds "
                "from zero to the step duration"
            )


def _require_powers(step: WorkoutStep, index: int) -> None:
    if step.step_type is WorkoutStepType.FREE_RIDE:
        if step.power_start is not None or step.power_end is not None:
            raise ValueError(f"step {index} power must be empty for a free ride")
        return
    if step.step_type is WorkoutStepType.STEADY:
        start = _require_power(step.power_start, index, "power_start")
        end = _require_power(step.power_end, index, "power_end")
        if start != end:
            raise ValueError(f"step {index} power_start and power_end must be equal")
        return
    _require_power(step.power_start, index, "power_start")
    _require_power(step.power_end, index, "power_end")


def _require_power(value: object, index: int, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"step {index} {field} must be a finite number greater than zero")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"step {index} {field} must be a finite number greater than zero")
    return number


def _whole_seconds(value: timedelta, field: str) -> int:
    if not isinstance(value, timedelta):
        raise ValueError(f"{field} must be whole seconds")
    seconds = value.total_seconds()
    if not seconds.is_integer():
        raise ValueError(f"{field} must be whole seconds")
    return int(seconds)


def _encode_step(step: WorkoutStep, step_id: int) -> dict[str, object]:
    seconds = int(step.duration.total_seconds())
    power = 0.0
    start = 0.0
    end = 0.0
    if step.step_type is WorkoutStepType.STEADY:
        power = float(step.power_start or 0)
    elif step.step_type in {WorkoutStepType.WARM_UP, WorkoutStepType.COOL_DOWN}:
        start = float(step.power_start or 0)
        end = float(step.power_end or 0)
    show_average = step.step_type is not WorkoutStepType.STEADY
    messages = [
        {
            "id": index,
            "message": message.text,
            "time": int(message.offset.total_seconds()),
        }
        for index, message in enumerate(step.messages, start=1)
    ]
    return {
        "Id": step_id,
        "Pace": 0,
        "IntervalId": 0,
        "WorkoutMessage": messages,
        "Rpm": 0 if step.cadence_rpm is None else step.cadence_rpm,
        "StepType": _STEP_TYPE_WIRE[step.step_type],
        "Power": power,
        "StartPower": start,
        "EndPower": end,
        "Time": seconds,
        "IsManualGrade": False,
        "ManualGradeValue": 0,
        "ShowAveragePower": show_average,
        "FlatRoad": 0,
    }


def _metrics(steps: Sequence[WorkoutStep]) -> tuple[int, float, int]:
    total = 0
    fourth_sum = 0.0
    powered = False
    try:
        for step in steps:
            seconds = int(step.duration.total_seconds())
            total += seconds
            fourth_sum += _step_fourth_sum(step, seconds)
            if step.step_type is not WorkoutStepType.FREE_RIDE:
                powered = True
    except OverflowError:
        raise ValueError("steps power is too large") from None
    if total <= 0 or not powered:
        return total, 0.0, 0
    mean_fourth = fourth_sum / total
    intensity = mean_fourth**0.25
    stress = total * intensity * intensity / 36
    if not math.isfinite(intensity) or not math.isfinite(stress):
        raise ValueError("steps intensity_factor or tss is not a finite number")
    return total, intensity, math.ceil(stress)


def _step_fourth_sum(step: WorkoutStep, seconds: int) -> float:
    if step.step_type is WorkoutStepType.FREE_RIDE:
        return 0.0
    if step.step_type is WorkoutStepType.STEADY:
        return float(step.power_start or 0) ** 4 * seconds
    start = float(step.power_start or 0)
    end = float(step.power_end or 0)
    if start == end:
        return start**4 * seconds
    if seconds == 1:
        return start**4
    total = 0.0
    for index in range(seconds):
        power = start + (end - start) * index / (seconds - 1)
        total += power**4
    return total


def _require_utf8(name: str, value: str) -> None:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(f"{name} must be valid UTF-8") from None


def _drop_sports_mode(item: dict[str, object]) -> None:
    for key in list(item):
        if str(key).casefold() == "sportsmodetype":
            del item[key]


def _has_field(item: dict[str, object], name: str) -> bool:
    folded = name.casefold()
    return any(str(key).casefold() == folded for key in item)


def _set_field(item: dict[str, object], name: str, value: object) -> None:
    folded = name.casefold()
    for key in item:
        if str(key).casefold() == folded:
            item[key] = value
            return
    item[name] = value
