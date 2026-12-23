"""Parse calendar list, create and delete responses."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import TypeVar
from urllib.parse import quote

from mywhoosh_api_client._errors import AuthenticationError, ResponseError, TokenRejectedError
from mywhoosh_api_client._models import CalendarEntry, CalendarEntryState, CalendarEntryType
from mywhoosh_api_client._payload import finite_number, int_code, json_object

CALENDAR_PATH = "/v1/task/date-range-task-list"
CALENDAR_CREATE_PATH = "/v1/task/create"
CALENDAR_DELETE_PATH = "/v1/task/"
_CREATED_UNKNOWN = "calendar entry may have been created; list the calendar before retrying"
_DELETED_UNKNOWN = "calendar entry may have been deleted; list the calendar before retrying"

_EnumT = TypeVar("_EnumT", bound=StrEnum)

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
    payload = parse_calendar_envelope(content, "calendar")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ResponseError("calendar response is incomplete: data:dict_type")
    tasks = data.get("taskList")
    if not isinstance(tasks, list):
        raise ResponseError("calendar response is incomplete: data.taskList:list_type")
    entries = [_parse_entry(item, index) for index, item in enumerate(tasks)]
    entries.sort(key=lambda entry: (entry.starts_at, entry.id))
    return tuple(entries)


def parse_calendar_envelope(content: bytes, kind: str) -> dict[str, object]:
    """Return a successful calendar envelope or raise."""
    return _checked_envelope(json_object(content, kind), kind)


def parse_created_entry(content: bytes) -> CalendarEntry:
    """Return the calendar entry from a create response."""
    try:
        payload = json_object(content, "calendar")
    except ResponseError:
        raise ResponseError(_CREATED_UNKNOWN) from None
    payload = _checked_envelope(payload, "calendar")
    try:
        return _parse_entry(payload.get("data"), prefix="data")
    except ResponseError:
        raise ResponseError(_CREATED_UNKNOWN) from None


def parse_deleted_entry(content: bytes) -> None:
    """Accept a successful delete response."""
    try:
        payload = json_object(content, "calendar")
    except ResponseError:
        raise ResponseError(_DELETED_UNKNOWN) from None
    _checked_envelope(payload, "calendar")


def _checked_envelope(payload: dict[str, object], kind: str) -> dict[str, object]:
    code = int_code(payload)
    if code == 401:
        raise TokenRejectedError(AuthenticationError("token was rejected")) from None
    if payload.get("status") is False:
        if code is None:
            raise ResponseError(f"{kind} response failed")
        raise ResponseError(f"{kind} response failed with code {code}")
    if code is not None and code != 200:
        raise ResponseError(f"{kind} response failed with code {code}")
    return payload


def create_workout_body(
    workout_id: str,
    start_epoch: int,
    *,
    title: str,
    duration_seconds: int,
    description: str | None,
    tss: float,
) -> dict[str, object]:
    """Return the full create body for one planned workout."""
    return {
        "TaskId": "",
        "CurDayId": "",
        "TaskType": "E_Simple_Workout",
        "TaskTypeId": workout_id,
        "TaskName": title,
        "TaskDescription": "" if description is None else description,
        "TaskState": "E_NotStarted",
        "TaskStartedTimeEpoc": start_epoch,
        "TaskEndEpochTime": start_epoch + duration_seconds,
        "DayNo": 0,
        "MapId": 0,
        "TSS": tss,
        "SportMode": "",
        "TotalKilometers": 0,
        "TotalElevation": 0,
    }


def duration_seconds(duration: object) -> int:
    """Return a positive duration in whole seconds, rounding fractions up."""
    if not isinstance(duration, timedelta):
        raise ValueError("duration must be a timedelta greater than zero")
    seconds = duration.total_seconds()
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("duration must be a timedelta greater than zero")
    return math.ceil(seconds)


def require_tss(value: object) -> float:
    """Return a finite non-negative training stress score."""
    number = finite_number(value)
    if number is None:
        raise ValueError("tss must be a finite number greater than or equal to zero")
    return number


def calendar_entry_path(entry_id: object) -> str:
    """Return the delete path for one calendar entry id."""
    if not isinstance(entry_id, str) or not _entry_id_allowed(entry_id):
        raise ValueError("entry_id is not a safe calendar identifier")
    return f"{CALENDAR_DELETE_PATH}{quote(entry_id, safe='')}"


def _entry_id_allowed(entry_id: str) -> bool:
    if entry_id == "" or entry_id in {".", ".."}:
        return False
    if any(char in entry_id for char in "/?#%"):
        return False
    return not any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in entry_id)


def _parse_entry(
    item: object,
    index: int | None = None,
    *,
    prefix: str | None = None,
) -> CalendarEntry:
    if prefix is None:
        prefix = f"data.taskList.{index}"
    if not isinstance(item, dict):
        raise ResponseError(f"calendar response is incomplete: {prefix}:dict_type")
    entry_id = item.get("TaskId")
    if not isinstance(entry_id, str) or entry_id == "":
        raise ResponseError(f"calendar response is incomplete: {prefix}.id")
    entry_type = _map_enum(item.get("TaskType"), _TYPE_MAP, CalendarEntryType.UNKNOWN)
    state = _map_enum(item.get("TaskState"), _STATE_MAP, CalendarEntryState.UNKNOWN)
    workout_id = _workout_id(item.get("TaskTypeId"), entry_type, f"{prefix}.workout_id")
    title = _optional_text(item.get("TaskName"), f"{prefix}.title")
    description = _optional_text(item.get("TaskDescription"), f"{prefix}.description")
    starts_at = _required_time(item.get("TaskStartedTimeEpoc"), f"{prefix}.starts_at")
    ends_at = _optional_end(item.get("TaskEndEpochTime"), f"{prefix}.ends_at")
    tss = _optional_tss(item.get("TSS"), f"{prefix}.tss")
    sport_type = _optional_text(item.get("SportMode"), f"{prefix}.sport_type")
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


def _map_enum(value: object, mapping: dict[str, _EnumT], unknown: _EnumT) -> _EnumT:
    if isinstance(value, str):
        mapped = mapping.get(value)
        if mapped is not None:
            return mapped
    return unknown


def _workout_id(value: object, entry_type: CalendarEntryType, field: str) -> str | None:
    if entry_type is not CalendarEntryType.WORKOUT:
        return None
    return _optional_text(value, field)


def _optional_text(value: object, field: str) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ResponseError(f"calendar response is incomplete: {field}")
    return value


def _optional_tss(value: object, field: str) -> float | None:
    if value is None:
        return None
    number = finite_number(value)
    if number is None:
        raise ResponseError(f"calendar response is incomplete: {field}")
    return number


def _required_time(value: object, field: str) -> datetime:
    parsed = _epoch_to_utc(value, field)
    if parsed is None:
        raise ResponseError(f"calendar response is incomplete: {field}")
    return parsed


def _optional_end(value: object, field: str) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, int | float) and not isinstance(value, bool) and value == 0:
        return None
    return _epoch_to_utc(value, field)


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
