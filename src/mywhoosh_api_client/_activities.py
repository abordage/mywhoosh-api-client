"""Parse activity pages, FIT download addresses and activity summaries."""

from __future__ import annotations

import logging
from collections import Counter

from pydantic import ValidationError

from mywhoosh_api_client._errors import AuthenticationError, ResponseError, TokenRejectedError
from mywhoosh_api_client._models import Activity, ActivityPage, ActivitySummary
from mywhoosh_api_client._payload import finite_number, incomplete_message, int_code, json_object

ACTIVITIES_PATH = "/v2/rider/profile/activities"
DOWNLOAD_PATH = "/v2/rider/profile/download-activity-file"
SUMMARY_PATH = "/v2/rider/profile/activity-info"
_SUMMARY_FIELDS = (
    ("normalizePower", "normalized_power_watts", False),
    ("totalWorkout", "work_kj", False),
    ("traningLoad", "tss", False),
    ("intensity", "intensity_factor", True),
    ("wattPerKg", "average_watts_per_kg", False),
)
_LOGGER = logging.getLogger("mywhoosh_api_client")
_FIELD_BY_KEY = {
    key: name
    for name, field in Activity.model_fields.items()
    for key in (name, field.alias)
    if key is not None
}


def parse_activities(content: bytes) -> ActivityPage:
    """Return one activity page from a list response."""
    payload = _checked_activity_envelope(json_object(content, "activities"), "activities")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ResponseError("activities response is incomplete: data:dict_type")
    results = data.get("results")
    if not isinstance(results, list):
        raise ResponseError("activities response is incomplete: data.results:list_type")
    activities: list[Activity] = []
    dropped: Counter[str] = Counter()
    for index, item in enumerate(results):
        if not isinstance(item, dict):
            raise ResponseError(
                f"activities response is incomplete: data.results.{index}:dict_type"
            )
        activity, fields = _parse_activity(item, index)
        activities.append(activity)
        dropped.update(fields)
    for field, count in dropped.items():
        _LOGGER.warning("activity field %s dropped on %s records", field, count)
    return ActivityPage(
        activities=tuple(activities),
        current_page=_optional_page_int(data, "currentPage"),
        total_pages=_optional_page_int(data, "totalPages"),
        total_count=_optional_page_int(data, "totalCount"),
    )


def parse_download_url(content: bytes) -> str:
    """Return the FIT file address from a download response."""
    payload = _checked_activity_envelope(json_object(content, "download"), "download")
    data = payload.get("data")
    if not isinstance(data, str) or data == "":
        raise ResponseError("download response is incomplete: data:str_type")
    return data


def parse_activity_summary(content: bytes) -> ActivitySummary:
    """Return the activity summary from an activity-info response."""
    payload = _checked_activity_envelope(
        json_object(content, "activity summary"),
        "activity summary",
    )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ResponseError("activity summary response is incomplete: data:dict_type")
    if not any(server in data for server, _public, _percent in _SUMMARY_FIELDS):
        raise ResponseError("activity summary response is incomplete: data")
    values: dict[str, float | None] = {}
    for server, public, percent in _SUMMARY_FIELDS:
        values[public] = _summary_metric(data, server, public, percent=percent)
    return ActivitySummary.model_validate(values)


def _checked_activity_envelope(payload: dict[str, object], kind: str) -> dict[str, object]:
    code = int_code(payload)
    if code == 401:
        raise TokenRejectedError(AuthenticationError("token was rejected")) from None
    if payload.get("error") is True:
        if code is None:
            raise ResponseError(f"{kind} response failed")
        raise ResponseError(f"{kind} response failed with code {code}")
    if code is not None and code != 200:
        raise ResponseError(f"{kind} response failed with code {code}")
    return payload


def _summary_metric(
    data: dict[str, object],
    server: str,
    public: str,
    *,
    percent: bool,
) -> float | None:
    if server not in data or data[server] is None:
        return None
    number = finite_number(data[server])
    if number is None:
        raise ResponseError(f"activity summary response is incomplete: {public}")
    if percent:
        return number / 100.0
    return number


def _parse_activity(item: dict[str, object], index: int) -> tuple[Activity, tuple[str, ...]]:
    incomplete = "activities response is incomplete"
    try:
        return Activity.model_validate(item), ()
    except ValidationError as exc:
        fields = _failed_fields(exc)
        if not fields or "id" in fields:
            incomplete = incomplete_message(
                "activities",
                exc,
                location_prefix=f"data.results.{index}",
            )
        else:
            cleaned = {
                key: value for key, value in item.items() if _FIELD_BY_KEY.get(key) not in fields
            }
            try:
                return Activity.model_validate(cleaned), fields
            except ValidationError as retry_exc:
                incomplete = incomplete_message(
                    "activities",
                    retry_exc,
                    location_prefix=f"data.results.{index}",
                )
    raise ResponseError(incomplete)


def _failed_fields(exc: ValidationError) -> tuple[str, ...]:
    names: list[str] = []
    seen: set[str] = set()
    for error in exc.errors():
        loc = error.get("loc", ())
        if not loc:
            return ()
        public = _FIELD_BY_KEY.get(str(loc[0]))
        if public is None:
            return ()
        if public not in seen:
            seen.add(public)
            names.append(public)
    return tuple(names)


def _optional_page_int(data: dict[str, object], key: str) -> int | None:
    if key not in data or data[key] is None:
        return None
    value = data[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ResponseError(f"activities response is incomplete: data.{key}:int_type")
    return value
