"""Response models. Unknown fields do not fail validation."""

import re
from collections.abc import Sequence
from datetime import date, timedelta
from enum import StrEnum
from typing import ClassVar, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
)

from mywhoosh_api_client._payload import finite_number

_DURATION = re.compile(r"^(\d{2,}):([0-5]\d):([0-5]\d)(?:\.(\d+))?$")
_ISO_DURATION = TypeAdapter(timedelta)
_ZERO = timedelta(0)


class SportType(StrEnum):
    """Sport type: cycling, or unknown."""

    CYCLING = "cycling"
    UNKNOWN = "unknown"


class RouteType(StrEnum):
    """Route type: circuit, sprint, sprint with a loop, or unknown."""

    CIRCUIT = "circuit"
    SPRINT = "sprint"
    SPRINT_WITH_LOOP = "sprint_with_loop"
    UNKNOWN = "unknown"


class RouteSegmentType(StrEnum):
    """Route segment type: climb, sprint, or unknown."""

    CLIMB = "climb"
    SPRINT = "sprint"
    UNKNOWN = "unknown"


class AchievementCategory(StrEnum):
    """Achievement category: general, world, arcade, or unknown."""

    GENERAL = "general"
    WORLD = "world"
    ARCADE = "arcade"
    UNKNOWN = "unknown"


_ACTIVITY_SPORT_TYPES = {"cycling": SportType.CYCLING}


def _map_sport_type(value: object, mapping: dict[str, SportType]) -> object:
    if value is None or isinstance(value, SportType):
        return value
    if value == "":
        return None
    if isinstance(value, str):
        mapped = mapping.get(value)
        if mapped is not None:
            return mapped
        return SportType.UNKNOWN
    return value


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

    Only ``id`` is shown in ``repr``. Duration is the value reported by the
    server and may differ from the duration shown in the official app.
    Construction also accepts a ``timedelta`` and the ISO 8601 string written
    by ``model_dump_json``. A negative duration is rejected.
    ``average_power_watts`` is watts. ``average_heart_rate_bpm`` is beats per
    minute; zero is ``None``. ``elevation_m`` is elevation gain in metres, not
    altitude above sea level.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(
        frozen=True, extra="ignore", populate_by_name=True
    )

    id: str = Field(min_length=1)
    title: str | None = Field(default=None, repr=False)
    type: str | None = Field(default=None, repr=False)
    sport_type: SportType | None = Field(default=None, alias="sportType", repr=False)
    route_name: str | None = Field(default=None, alias="routeName", repr=False)
    started_at: AwareDatetime | None = Field(default=None, alias="startDatetime", repr=False)
    created_at: AwareDatetime | None = Field(default=None, alias="createdAt", repr=False)
    distance_km: float | None = Field(default=None, alias="distance", repr=False)
    duration: timedelta | None = Field(default=None, alias="rideDuration", repr=False)
    activity_file_id: str | None = Field(default=None, alias="activityFileId", repr=False)
    average_power_watts: float | None = Field(default=None, alias="watt", repr=False)
    average_heart_rate_bpm: float | None = Field(default=None, alias="heartrate", repr=False)
    elevation_m: float | None = Field(default=None, alias="elevation", repr=False)

    @field_validator("sport_type", mode="before")
    @classmethod
    def _sport_type(cls, value: object) -> object:
        return _map_sport_type(value, _ACTIVITY_SPORT_TYPES)

    @field_validator("activity_file_id", mode="before")
    @classmethod
    def _activity_file_id(cls, value: object) -> object:
        if value == "":
            return None
        return value

    @field_validator("distance_km", "average_power_watts", "elevation_m", mode="before")
    @classmethod
    def _metric(cls, value: object) -> float | None:
        return _activity_metric(value, zero_as_none=False)

    @field_validator("average_heart_rate_bpm", mode="before")
    @classmethod
    def _heart_rate(cls, value: object) -> float | None:
        return _activity_metric(value, zero_as_none=True)

    @field_validator("duration", mode="before")
    @classmethod
    def _duration(cls, value: object) -> timedelta | None:
        if value is None:
            return None
        if isinstance(value, timedelta):
            return _checked_duration(value)
        if not isinstance(value, str):
            raise ValueError("invalid duration")
        matched = _DURATION.fullmatch(value)
        if matched is not None:
            hours, minutes, seconds, fraction = matched.groups()
            try:
                total = int(hours) * 3600 + int(minutes) * 60 + int(seconds)
                if fraction is None:
                    return timedelta(seconds=total)
                return timedelta(seconds=total + int(fraction) / (10 ** len(fraction)))
            except OverflowError:
                raise ValueError("invalid duration") from None
        if value[:1] in {"P", "-"}:
            try:
                return _checked_duration(_ISO_DURATION.validate_python(value))
            except (ValidationError, ValueError, OverflowError):
                raise ValueError("invalid duration") from None
        raise ValueError("invalid duration")


def _checked_duration(value: timedelta) -> timedelta:
    if value < _ZERO:
        raise ValueError("invalid duration")
    return value


def _activity_metric(value: object, *, zero_as_none: bool) -> float | None:
    if value is None:
        return None
    number = finite_number(value)
    if number is None:
        raise ValueError("invalid metric")
    if zero_as_none and number == 0:
        return None
    return number


class ActivityPage(BaseModel):
    """One page of activities. Page counters are absent when the server omitted them."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore")

    activities: tuple[Activity, ...]
    current_page: int | None = None
    total_pages: int | None = None
    total_count: int | None = None


class ActivitySummary(BaseModel):
    """Server summary of one activity.

    All fields are omitted from ``repr``. ``normalized_power_watts`` is watts.
    ``work_kj`` is kilojoules. ``tss`` is the server training load.
    ``intensity_factor`` is a fraction. ``average_watts_per_kg`` is watts per
    kilogram. Zero is kept. A missing field is ``None``.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore")

    normalized_power_watts: float | None = Field(default=None, repr=False)
    work_kj: float | None = Field(default=None, repr=False)
    tss: float | None = Field(default=None, repr=False)
    intensity_factor: float | None = Field(default=None, repr=False)
    average_watts_per_kg: float | None = Field(default=None, repr=False)

    def __repr__(self) -> str:
        return "ActivitySummary()"


class Gender(StrEnum):
    """Account gender: male, female, or unknown."""

    MALE = "male"
    FEMALE = "female"
    UNKNOWN = "unknown"


class CalendarEntryType(StrEnum):
    """Calendar entry type: workout, event, free ride, or unknown."""

    WORKOUT = "workout"
    EVENT = "event"
    FREE_RIDE = "free_ride"
    UNKNOWN = "unknown"


class CalendarEntryState(StrEnum):
    """Calendar entry state: not started, completed, or unknown."""

    NOT_STARTED = "not_started"
    COMPLETED = "completed"
    UNKNOWN = "unknown"


class RouteSegment(BaseModel):
    """One climb or sprint on a route. Distance is kilometres. Elevation is gain in metres.

    ``id``, ``name`` and ``type`` are shown in ``repr``.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore")

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    type: RouteSegmentType
    distance_km: float = Field(repr=False)
    elevation_m: float = Field(repr=False)
    description: str | None = Field(default=None, repr=False)


class Route(BaseModel):
    """One free-ride route. Distance is kilometres. Elevation is gain in metres.

    ``id``, ``name`` and ``world`` are shown in ``repr``.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore")

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    world: str = Field(min_length=1)
    distance_km: float = Field(repr=False)
    elevation_m: float = Field(repr=False)
    difficulty: int = Field(repr=False)
    type: RouteType = Field(repr=False)
    description: str | None = Field(default=None, repr=False)
    available_for_free_ride: bool = Field(repr=False)
    segments: tuple[RouteSegment, ...] = Field(default=(), repr=False)


class Achievement(BaseModel):
    """One achievement. ``goal`` and ``progress`` use the unit named in ``description``.

    ``id``, ``name`` and ``category`` are shown in ``repr``. Progress and
    completion are omitted from ``repr``.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore")

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str | None = Field(default=None, repr=False)
    category: AchievementCategory
    goal: float = Field(repr=False)
    progress: float | None = Field(default=None, repr=False)
    completed: bool = Field(repr=False)
    route_id: str | None = Field(default=None, repr=False)


class FavoriteWorkout(BaseModel):
    """One favorite workout. Only ``id`` is shown in ``repr``."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore")

    id: str = Field(min_length=1)
    title: str | None = Field(default=None, repr=False)


class WorkoutStepType(StrEnum):
    """Workout step type: warm-up, steady, cool-down, free ride, or unknown."""

    WARM_UP = "warm_up"
    STEADY = "steady"
    COOL_DOWN = "cool_down"
    FREE_RIDE = "free_ride"
    UNKNOWN = "unknown"


class WorkoutMessage(BaseModel):
    """One step message. ``offset`` is a ``timedelta`` from the start of the step.

    The text is omitted from ``repr``.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore")

    text: str = Field(min_length=1, repr=False)
    offset: timedelta

    def __repr__(self) -> str:
        return f"WorkoutMessage(offset={self.offset!r})"


def _step_messages(messages: object) -> tuple[WorkoutMessage, ...]:
    """Return messages as a tuple or raise ``ValueError``."""
    if isinstance(messages, str | bytes) or not isinstance(messages, Sequence):
        raise ValueError("messages must be a sequence of workout messages")
    checked: list[WorkoutMessage] = []
    for item in messages:
        if not isinstance(item, WorkoutMessage):
            raise ValueError("messages must be a sequence of workout messages")
        checked.append(item)
    return tuple(checked)


class WorkoutStep(BaseModel):
    """One workout step. Power values are fractions of FTP.

    Message texts are omitted from ``repr``.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore")

    step_type: WorkoutStepType
    duration: timedelta
    power_start: float | None = None
    power_end: float | None = None
    cadence_rpm: int | None = None
    messages: tuple[WorkoutMessage, ...] = Field(default=(), repr=False)

    def __repr__(self) -> str:
        return (
            "WorkoutStep("
            f"step_type={self.step_type!r}, "
            f"duration={self.duration!r}, "
            f"power_start={self.power_start!r}, "
            f"power_end={self.power_end!r}, "
            f"cadence_rpm={self.cadence_rpm!r})"
        )

    @classmethod
    def warm_up(
        cls,
        duration: timedelta,
        *,
        power_start: float,
        power_end: float,
        cadence_rpm: int | None = None,
        messages: Sequence[WorkoutMessage] = (),
    ) -> Self:
        """Return a warm-up step.

        Args:
            duration: Step length.
            power_start: Starting power as a fraction of FTP.
            power_end: Ending power as a fraction of FTP.
            cadence_rpm: Optional cadence in revolutions per minute.
            messages: Optional step messages.
        """
        return cls(
            step_type=WorkoutStepType.WARM_UP,
            duration=duration,
            power_start=power_start,
            power_end=power_end,
            cadence_rpm=cadence_rpm,
            messages=_step_messages(messages),
        )

    @classmethod
    def steady(
        cls,
        duration: timedelta,
        *,
        power: float,
        cadence_rpm: int | None = None,
        messages: Sequence[WorkoutMessage] = (),
    ) -> Self:
        """Return a steady step with one power value.

        Args:
            duration: Step length.
            power: Power as a fraction of FTP.
            cadence_rpm: Optional cadence in revolutions per minute.
            messages: Optional step messages.
        """
        return cls(
            step_type=WorkoutStepType.STEADY,
            duration=duration,
            power_start=power,
            power_end=power,
            cadence_rpm=cadence_rpm,
            messages=_step_messages(messages),
        )

    @classmethod
    def cool_down(
        cls,
        duration: timedelta,
        *,
        power_start: float,
        power_end: float,
        cadence_rpm: int | None = None,
        messages: Sequence[WorkoutMessage] = (),
    ) -> Self:
        """Return a cool-down step.

        Args:
            duration: Step length.
            power_start: Starting power as a fraction of FTP.
            power_end: Ending power as a fraction of FTP.
            cadence_rpm: Optional cadence in revolutions per minute.
            messages: Optional step messages.
        """
        return cls(
            step_type=WorkoutStepType.COOL_DOWN,
            duration=duration,
            power_start=power_start,
            power_end=power_end,
            cadence_rpm=cadence_rpm,
            messages=_step_messages(messages),
        )

    @classmethod
    def free_ride(
        cls,
        duration: timedelta,
        *,
        cadence_rpm: int | None = None,
        messages: Sequence[WorkoutMessage] = (),
    ) -> Self:
        """Return a free-ride step.

        Args:
            duration: Step length.
            cadence_rpm: Optional cadence in revolutions per minute.
            messages: Optional step messages.
        """
        return cls(
            step_type=WorkoutStepType.FREE_RIDE,
            duration=duration,
            cadence_rpm=cadence_rpm,
            messages=_step_messages(messages),
        )


class Workout(BaseModel):
    """One catalog workout. Duration is a ``timedelta``.

    Only ``id`` and ``title`` are shown in ``repr``.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore")

    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str | None = Field(default=None, repr=False)
    duration: timedelta = Field(repr=False)
    tss: float | None = Field(default=None, repr=False)
    category: str = Field(min_length=1, repr=False)
    intensity_factor: float | None = Field(default=None, repr=False)
    steps: tuple[WorkoutStep, ...] = Field(default=(), repr=False)


class CustomWorkout(BaseModel):
    """One custom workout. Duration is a ``timedelta``.

    Only ``id`` is shown in ``repr``.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore")

    id: str = Field(min_length=1)
    title: str = Field(min_length=1, repr=False)
    description: str | None = Field(default=None, repr=False)
    duration: timedelta = Field(repr=False)
    tss: float | None = Field(default=None, repr=False)
    intensity_factor: float | None = Field(default=None, repr=False)
    steps: tuple[WorkoutStep, ...] = Field(default=(), repr=False)


class ZwoWorkout(BaseModel):
    """One workout read from a ZWO file.

    Only the number of steps is shown in ``repr``.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore")

    title: str = Field(min_length=1, repr=False)
    description: str | None = Field(default=None, repr=False)
    steps: tuple[WorkoutStep, ...] = Field(default=(), repr=False)

    def __repr__(self) -> str:
        return f"ZwoWorkout(steps={len(self.steps)})"


class CalendarEntry(BaseModel):
    """One calendar entry. Times are UTC.

    Only ``id`` is shown in ``repr``.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore")

    id: str = Field(min_length=1)
    type: CalendarEntryType = Field(repr=False)
    state: CalendarEntryState = Field(repr=False)
    workout_id: str | None = Field(default=None, repr=False)
    title: str | None = Field(default=None, repr=False)
    description: str | None = Field(default=None, repr=False)
    starts_at: AwareDatetime = Field(repr=False)
    ends_at: AwareDatetime | None = Field(default=None, repr=False)
    tss: float | None = Field(default=None, repr=False)
    sport_type: SportType | None = Field(default=None, repr=False)


class BestPower(BaseModel):
    """Best recorded power for fixed durations. Values are watts.

    A missing value or zero is ``None``. Zero means the server has no record
    for that duration. All fields are omitted from ``repr``.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore")

    seconds_5: float | None = Field(default=None, repr=False)
    seconds_30: float | None = Field(default=None, repr=False)
    minutes_1: float | None = Field(default=None, repr=False)
    minutes_3: float | None = Field(default=None, repr=False)
    minutes_5: float | None = Field(default=None, repr=False)
    minutes_12: float | None = Field(default=None, repr=False)
    minutes_20: float | None = Field(default=None, repr=False)
    minutes_30: float | None = Field(default=None, repr=False)
    minutes_60: float | None = Field(default=None, repr=False)

    def __repr__(self) -> str:
        return "BestPower()"


class PowerPassport(BaseModel):
    """All-time power passport. Values are watts.

    A missing value or zero is ``None``. The durations differ from
    ``BestPower``: this group has 6 seconds and does not have 5 seconds,
    1, 5, 20, 30 or 60 minutes. All fields are omitted from ``repr``.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore")

    seconds_6: float | None = Field(default=None, repr=False)
    seconds_30: float | None = Field(default=None, repr=False)
    minutes_3: float | None = Field(default=None, repr=False)
    minutes_12: float | None = Field(default=None, repr=False)

    def __repr__(self) -> str:
        return "PowerPassport()"


class ProfileTotals(BaseModel):
    """Lifetime totals from the profile.

    Zero stays zero. ``distance_km`` is kilometres. ``ride_time`` is a
    ``timedelta`` built from the server value in seconds. ``elevation_m`` is
    metres. ``calories_kcal`` is kilocalories. All fields are omitted from
    ``repr``.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore")

    distance_km: float | None = Field(default=None, repr=False)
    ride_time: timedelta | None = Field(default=None, repr=False)
    elevation_m: float | None = Field(default=None, repr=False)
    calories_kcal: float | None = Field(default=None, repr=False)

    def __repr__(self) -> str:
        return "ProfileTotals()"


class Profile(BaseModel):
    """Account profile read from the server.

    Weight is kilograms, height is centimetres, FTP and power are watts, and
    heart rate is beats per minute. For weight, height, FTP, power and heart
    rate, zero is ``None``. Totals and progress keep zero. A missing key or
    ``null`` is ``None``. An empty name is ``None``. A missing or incomplete
    birth date is ``None``. An impossible date raises ``ResponseError``. All
    personal fields are omitted from ``repr``.
    ``level`` and ``xp`` are the cycling values. Running and rowing have their
    own level and XP since MyWhoosh 5.8.0:
    https://mywhoosh.com/mywhoosh-5-8-0-more-ways-to-row-more-ways-to-progress/
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore")

    weight_kg: float | None = Field(default=None, repr=False)
    height_cm: float | None = Field(default=None, repr=False)
    ftp_watts: float | None = Field(default=None, repr=False)
    max_power_watts: float | None = Field(default=None, repr=False)
    max_heart_rate_bpm: float | None = Field(default=None, repr=False)
    first_name: str | None = Field(default=None, repr=False)
    last_name: str | None = Field(default=None, repr=False)
    birth_date: date | None = Field(default=None, repr=False)
    gender: Gender | None = Field(default=None, repr=False)
    level: int | None = Field(default=None, repr=False)
    xp: int | None = Field(default=None, repr=False)
    coins: int | None = Field(default=None, repr=False)
    gems: int | None = Field(default=None, repr=False)
    best_power: BestPower = Field(repr=False)
    power_passport: PowerPassport = Field(repr=False)
    totals: ProfileTotals = Field(repr=False)

    def __repr__(self) -> str:
        return "Profile()"
