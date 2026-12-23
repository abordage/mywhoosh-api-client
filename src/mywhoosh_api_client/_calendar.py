"""Parse calendar list responses."""

from __future__ import annotations

import math
from datetime import UTC, datetime

from mywhoosh_api_client._errors import AuthenticationError, ResponseError, TokenRejectedError
from mywhoosh_api_client._models import CalendarEntry, CalendarEntryState, CalendarEntryType
from mywhoosh_api_client._payload import int_code, json_object

CALENDAR_PATH = "/v1/task/date-range-task-list"

_TYPE_MAP = {
    "E_Simple_Workout": CalendarEntryType.WORKOUT,
    "E_Event": CalendarEntryType.EVENT,
    "E_FreeRide": CalendarEntryType.FREE_RIDE,
}
_STATE_MAP = {
    "E_NotStarted": CalendarEntryState.NOT_STARTED,
    "E_Completed": CalendarEntryState.COMPLETED,
}


def parse_calendar(content: bytes) -> tuple[CalendarEntry, ...]:
    """Return calendar entries from a list response, sorted by start then id."""
    payload = json_object(content, "calendar")
    code = int_code(payload)
    if code == 401:
        raise TokenRejectedError(AuthenticationError("token was rejected")) from None
    if payload.get("error") is True:
        if code is None:
            raise ResponseError("calendar response failed")
        raise ResponseError(f"calendar response failed with code {code}")
    if code is not None and code != 200:
        raise ResponseError(f"calendar response failed with code {code}")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ResponseError("calendar response is incomplete: data:dict_type")
    tasks = data.get("taskList")
    if not isinstance(tasks, list):
        raise ResponseError("calendar response is incomplete: data.taskList:list_type")
    entries = [_parse_entry(item, index) for index, item in enumerate(tasks)]
    entries.sort(key=lambda entry: (entry.starts_at, entry.id))
    return tuple(entries)


def _parse_entry(item: object, index: int) -> CalendarEntry:
    if not isinstance(item, dict):
        raise ResponseError(f"calendar response is incomplete: data.taskList.{index}:dict_type")
    entry_id = item.get("TaskId")
    if not isinstance(entry_id, str) or entry_id == "":
        raise ResponseError("calendar response is incomplete: id")
    entry_type = _map_type(item.get("TaskType"))
    state = _map_state(item.get("TaskState"))
    workout_id = _workout_id(item.get("TaskTypeId"), entry_type)
    title = _optional_text(item.get("TaskName"))
    description = _optional_text(item.get("TaskDescription"))
    starts_at = _required_time(item.get("TaskStartedTimeEpoc"), "starts_at")
    ends_at = _optional_end(item.get("TaskEndEpochTime"))
    tss = _optional_tss(item.get("TSS"))
    sport_type = _optional_text(item.get("SportMode"))
    return CalendarEntry(
        id=entry_id,
        type=entry_type,
        state=state,
        workout_id=workout_id,
        title=title,
        description=description,
        starts_at=starts_at,
        ends_at=ends_at,
        tss=tss,
        sport_type=sport_type,
    )


def _map_type(value: object) -> CalendarEntryType:
    if isinstance(value, str):
        mapped = _TYPE_MAP.get(value)
        if mapped is not None:
            return mapped
    return CalendarEntryType.UNKNOWN


def _map_state(value: object) -> CalendarEntryState:
    if isinstance(value, str):
        mapped = _STATE_MAP.get(value)
        if mapped is not None:
            return mapped
    return CalendarEntryState.UNKNOWN


def _workout_id(value: object, entry_type: CalendarEntryType) -> str | None:
    if entry_type is not CalendarEntryType.WORKOUT:
        return None
    if value is None:
        return None
    if not isinstance(value, str) or value == "":
        return None
    return value


def _optional_text(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or value == "":
        return None
    return value


def _optional_tss(value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ResponseError("calendar response is incomplete: tss")
    try:
        number = float(value)
    except OverflowError:
        raise ResponseError("calendar response is incomplete: tss") from None
    if not math.isfinite(number):
        raise ResponseError("calendar response is incomplete: tss")
    return number


def _required_time(value: object, field: str) -> datetime:
    parsed = _epoch_to_utc(value, field)
    if parsed is None:
        raise ResponseError(f"calendar response is incomplete: {field}")
    return parsed


def _optional_end(value: object) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ResponseError("calendar response is incomplete: ends_at")
    if isinstance(value, int | float) and not isinstance(value, bool) and value == 0:
        return None
    return _epoch_to_utc(value, "ends_at")


def _epoch_to_utc(value: object, field: str) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ResponseError(f"calendar response is incomplete: {field}")
    if isinstance(value, float) and not value.is_integer():
        raise ResponseError(f"calendar response is incomplete: {field}")
    try:
        seconds = int(value)
    except (OverflowError, ValueError):
        raise ResponseError(f"calendar response is incomplete: {field}") from None
    if seconds < 0:
        raise ResponseError(f"calendar response is incomplete: {field}")
    try:
        return datetime.fromtimestamp(seconds, UTC)
    except (OverflowError, OSError, ValueError):
        raise ResponseError(f"calendar response is incomplete: {field}") from None
