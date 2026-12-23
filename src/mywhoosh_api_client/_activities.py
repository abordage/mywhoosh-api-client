"""Parse activity pages and FIT download addresses."""

from __future__ import annotations

import logging
from collections import Counter

from pydantic import ValidationError

from mywhoosh_api_client._errors import AuthenticationError, ResponseError, TokenRejectedError
from mywhoosh_api_client._models import Activity, ActivityPage
from mywhoosh_api_client._payload import incomplete_message, int_code, json_object

ACTIVITIES_PATH = "/v2/rider/profile/activities"
DOWNLOAD_PATH = "/v2/rider/profile/download-activity-file"
_LOGGER = logging.getLogger("mywhoosh_api_client")
_FIELD_BY_KEY = {
    key: name
    for name, field in Activity.model_fields.items()
    for key in (name, field.alias)
    if key is not None
}


def parse_activities(content: bytes) -> ActivityPage:
    """Return one activity page from a list response."""
    payload = json_object(content, "activities")
    code = int_code(payload)
    if code == 401:
        raise TokenRejectedError(AuthenticationError("token was rejected")) from None
    if payload.get("error") is True:
        if code is None:
            raise ResponseError("activities response failed")
        raise ResponseError(f"activities response failed with code {code}")
    if code is not None and code != 200:
        raise ResponseError(f"activities response failed with code {code}")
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
    payload = json_object(content, "download")
    code = int_code(payload)
    if code == 401:
        raise TokenRejectedError(AuthenticationError("token was rejected")) from None
    if payload.get("error") is True:
        if code is None:
            raise ResponseError("download response failed")
        raise ResponseError(f"download response failed with code {code}")
    if code is not None and code != 200:
        raise ResponseError(f"download response failed with code {code}")
    data = payload.get("data")
    if not isinstance(data, str) or data == "":
        raise ResponseError("download response is incomplete: data:str_type")
    return data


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
