"""Parse workout steps from catalog and custom workout records."""

from __future__ import annotations

import math
from datetime import timedelta

from mywhoosh_api_client._errors import ResponseError
from mywhoosh_api_client._models import WorkoutMessage, WorkoutStep, WorkoutStepType
from mywhoosh_api_client._payload import finite_number, optional_text

_STEP_TYPES = {
    "e_warmup": WorkoutStepType.WARM_UP,
    "e_normal": WorkoutStepType.STEADY,
    "e_cooldown": WorkoutStepType.COOL_DOWN,
    "e_freeride": WorkoutStepType.FREE_RIDE,
}


def folded_object(item: dict[str, object]) -> dict[str, object]:
    """Return a copy with case-insensitive keys."""
    return {str(key).casefold(): value for key, value in item.items()}


def parse_steps(item: dict[str, object], prefix: str, kind: str) -> tuple[WorkoutStep, ...]:
    """Return steps ordered by ``Id``. Field names ignore case."""
    raw_steps = _step_records(item, prefix, kind)
    parsed: list[tuple[int, WorkoutStep]] = []
    seen: set[int] = set()
    for index, raw in enumerate(raw_steps):
        step_prefix = f"{prefix}.steps.{index}"
        step_id = _step_id(raw.get("id"), f"{step_prefix}.id", kind)
        if step_id in seen:
            raise ResponseError(f"{kind} response is incomplete: {step_prefix}.id")
        seen.add(step_id)
        parsed.append((step_id, _parse_step(raw, step_prefix, kind)))
    parsed.sort(key=lambda pair: pair[0])
    return tuple(step for _step_id, step in parsed)


def _step_records(
    item: dict[str, object],
    prefix: str,
    kind: str,
) -> list[dict[str, object]]:
    for name in ("workoutstepsarray", "workoutstepstmap", "workoutsteps"):
        records = _records(item.get(name), f"{prefix}.{name}", kind)
        if records:
            return records
    return []


def _records(value: object, field: str, kind: str) -> list[dict[str, object]]:
    if value is None:
        return []
    if isinstance(value, list):
        records: list[dict[str, object]] = []
        for index, item in enumerate(value):
            if not isinstance(item, dict):
                raise ResponseError(f"{kind} response is incomplete: {field}.{index}")
            records.append(folded_object(item))
        return records
    if isinstance(value, dict):
        records = []
        for key, item in value.items():
            if not isinstance(item, dict):
                raise ResponseError(f"{kind} response is incomplete: {field}.{key}")
            records.append(folded_object(item))
        return records
    raise ResponseError(f"{kind} response is incomplete: {field}")


def _parse_step(item: dict[str, object], prefix: str, kind: str) -> WorkoutStep:
    step_type = _step_type(item.get("steptype"))
    seconds = _step_seconds(item.get("time"), f"{prefix}.duration", kind)
    try:
        duration = timedelta(seconds=seconds)
    except OverflowError:
        raise ResponseError(f"{kind} response is incomplete: {prefix}.duration") from None
    power_start, power_end = _powers(item, step_type, prefix, kind)
    return WorkoutStep(
        step_type=step_type,
        duration=duration,
        power_start=power_start,
        power_end=power_end,
        cadence_rpm=_cadence(item.get("rpm"), f"{prefix}.cadence_rpm", kind),
        messages=_messages(item.get("workoutmessage"), prefix, kind),
    )


def _step_type(value: object) -> WorkoutStepType:
    if not isinstance(value, str) or value == "":
        return WorkoutStepType.OTHER
    return _STEP_TYPES.get(value.casefold(), WorkoutStepType.OTHER)


def _powers(
    item: dict[str, object],
    step_type: WorkoutStepType,
    prefix: str,
    kind: str,
) -> tuple[float | None, float | None]:
    if step_type is WorkoutStepType.FREE_RIDE or step_type is WorkoutStepType.OTHER:
        return None, None
    if step_type is WorkoutStepType.STEADY:
        power = _power(item.get("power"), f"{prefix}.power", kind)
        return power, power
    return (
        _power(item.get("startpower"), f"{prefix}.power_start", kind),
        _power(item.get("endpower"), f"{prefix}.power_end", kind),
    )


def _power(value: object, field: str, kind: str) -> float:
    number = finite_number(value)
    if number is None:
        raise ResponseError(f"{kind} response is incomplete: {field}")
    return number


def _cadence(value: object, field: str, kind: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ResponseError(f"{kind} response is incomplete: {field}")
    if value == 0:
        return None
    if value < 0:
        raise ResponseError(f"{kind} response is incomplete: {field}")
    return value


def _messages(value: object, prefix: str, kind: str) -> tuple[WorkoutMessage, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ResponseError(f"{kind} response is incomplete: {prefix}.messages")
    messages: list[WorkoutMessage] = []
    for index, item in enumerate(value):
        message_prefix = f"{prefix}.messages.{index}"
        if not isinstance(item, dict):
            raise ResponseError(f"{kind} response is incomplete: {message_prefix}")
        folded = folded_object(item)
        text = optional_text(folded.get("message"), f"{message_prefix}.text", kind)
        if text is None:
            raise ResponseError(f"{kind} response is incomplete: {message_prefix}.text")
        seconds = _message_seconds(folded.get("time"))
        if seconds is None:
            raise ResponseError(f"{kind} response is incomplete: {message_prefix}.offset")
        try:
            offset = timedelta(seconds=seconds)
        except OverflowError:
            raise ResponseError(f"{kind} response is incomplete: {message_prefix}.offset") from None
        messages.append(WorkoutMessage(text=text, offset=offset))
    return tuple(messages)


def _message_seconds(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    if not math.isfinite(number):
        return None
    return number


def _step_id(value: object, field: str, kind: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ResponseError(f"{kind} response is incomplete: {field}")
    return value


def _step_seconds(value: object, field: str, kind: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ResponseError(f"{kind} response is incomplete: {field}")
    return value
