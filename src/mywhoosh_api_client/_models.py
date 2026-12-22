"""Response models. Unknown fields do not fail validation."""

import math
import re
from datetime import timedelta
from typing import ClassVar

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

_DURATION = re.compile(r"^(\d{2,}):([0-5]\d):([0-5]\d)(?:\.(\d+))?$")


class LoginResult(BaseModel):
    """Successful login. Tokens stay in the session store."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore")

    whoosh_id: str | None = None


class _LoginResponse(BaseModel):
    """Parsed login body. Token fields are omitted from the representation."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    access_token: str = Field(alias="AccessToken", repr=False)
    refresh_token: str | None = Field(default=None, alias="RefreshToken", repr=False)
    whoosh_id: str | None = Field(default=None, alias="WhooshId")


class Activity(BaseModel):
    """One activity. Distance is kilometres. Duration is the server value.

    The identifier, title, route, times, distance, duration and file id are
    omitted from ``repr``. Distance in kilometres was checked against the
    official app on one activity on 2026-12-22. Duration is the value reported
    by the server and may differ from the duration shown in the app.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(
        frozen=True, extra="ignore", populate_by_name=True
    )

    id: str = Field(min_length=1, repr=False)
    title: str | None = Field(default=None, repr=False)
    type: str | None = None
    sport_type: str | None = Field(default=None, alias="sportType")
    route_name: str | None = Field(default=None, alias="routeName", repr=False)
    started_at: AwareDatetime | None = Field(default=None, alias="startDatetime", repr=False)
    created_at: AwareDatetime | None = Field(default=None, alias="createdAt", repr=False)
    distance_km: float | None = Field(default=None, alias="distance", repr=False)
    duration: timedelta | None = Field(default=None, alias="rideDuration", repr=False)
    activity_file_id: str | None = Field(default=None, alias="activityFileId", repr=False)

    @field_validator("activity_file_id", mode="before")
    @classmethod
    def _activity_file_id(cls, value: object) -> object:
        if value == "":
            return None
        return value

    @field_validator("distance_km", mode="before")
    @classmethod
    def _distance_km(cls, value: object) -> float | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError("invalid distance")
        try:
            number = float(value)
        except OverflowError:
            raise ValueError("invalid distance") from None
        if not math.isfinite(number):
            raise ValueError("invalid distance")
        return number

    @field_validator("duration", mode="before")
    @classmethod
    def _duration(cls, value: object) -> timedelta | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("invalid duration")
        matched = _DURATION.fullmatch(value)
        if matched is None:
            raise ValueError("invalid duration")
        hours, minutes, seconds, fraction = matched.groups()
        try:
            total = int(hours) * 3600 + int(minutes) * 60 + int(seconds)
            if fraction is None:
                return timedelta(seconds=total)
            return timedelta(seconds=total + int(fraction) / (10 ** len(fraction)))
        except OverflowError:
            raise ValueError("invalid duration") from None

    def __repr__(self) -> str:
        return "Activity()"


class ActivityPage(BaseModel):
    """One page of activities. Page counters are absent when the server omitted them."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore")

    activities: tuple[Activity, ...]
    current_page: int | None = None
    total_pages: int | None = None
    total_count: int | None = None
