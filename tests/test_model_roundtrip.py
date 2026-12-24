from datetime import UTC, date, datetime, timedelta

import pytest
from pydantic import BaseModel, ValidationError

import mywhoosh_api_client
from mywhoosh_api_client import (
    Achievement,
    AchievementCategory,
    Activity,
    ActivityPage,
    ActivitySummary,
    BestPower,
    CalendarEntry,
    CalendarEntryState,
    CalendarEntryType,
    CustomWorkout,
    FavoriteWorkout,
    Gender,
    LoginResult,
    PowerPassport,
    Profile,
    ProfileTotals,
    Route,
    RouteSegment,
    RouteSegmentType,
    RouteType,
    SportType,
    Workout,
    WorkoutMessage,
    WorkoutStep,
    ZwoWorkout,
)

STARTED = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
ENDED = datetime(2026, 12, 22, 11, 0, tzinfo=UTC)
DURATION = timedelta(hours=1, seconds=2, microseconds=3)
STEP = WorkoutStep.steady(timedelta(seconds=120), power=0.8, cadence_rpm=90)
MESSAGE = WorkoutMessage(text="Hold", offset=timedelta(seconds=10))
SEGMENT = RouteSegment(
    id="segment-1",
    name="Climb",
    type=RouteSegmentType.CLIMB,
    distance_km=1.2,
    elevation_m=80.0,
    description="Steep",
)
ACTIVITY = Activity(
    id="activity-1",
    title="Ride",
    type="ride",
    sport_type=SportType.CYCLING,
    route_name="Loop",
    started_at=STARTED,
    created_at=STARTED,
    distance_km=12.5,
    duration=DURATION,
    activity_file_id="file-1",
    average_power_watts=180.0,
    average_heart_rate_bpm=140.0,
    elevation_m=220.0,
)
WORKOUT = Workout(
    id="workout-1",
    title="Tempo",
    description="Steady",
    duration=timedelta(seconds=120),
    tss=40.0,
    category="endurance",
    intensity_factor=0.75,
    steps=(STEP,),
)
CUSTOM = CustomWorkout(
    id="custom-1",
    title="Custom tempo",
    description="Steady",
    duration=timedelta(seconds=120),
    tss=40.0,
    intensity_factor=0.75,
    steps=(STEP,),
)

EXAMPLES: dict[str, BaseModel] = {
    "Achievement": Achievement(
        id="achievement-1",
        name="First ride",
        description="Finish a ride",
        category=AchievementCategory.GENERAL,
        goal=1.0,
        progress=1.0,
        completed=True,
        route_id="route-1",
    ),
    "Activity": ACTIVITY,
    "ActivityPage": ActivityPage(
        activities=(ACTIVITY,),
        current_page=1,
        total_pages=2,
        total_count=3,
    ),
    "ActivitySummary": ActivitySummary(
        activity_file_id="file-1",
        normalized_power_watts=190.0,
        work_kj=650.0,
        tss=55.0,
        intensity_factor=0.82,
        average_watts_per_kg=2.6,
    ),
    "BestPower": BestPower(
        seconds_5=800.0,
        seconds_30=500.0,
        minutes_1=400.0,
        minutes_3=320.0,
        minutes_5=300.0,
        minutes_12=280.0,
        minutes_20=270.0,
        minutes_30=260.0,
        minutes_60=240.0,
    ),
    "CalendarEntry": CalendarEntry(
        id="entry-1",
        type=CalendarEntryType.WORKOUT,
        state=CalendarEntryState.NOT_STARTED,
        workout_id="workout-1",
        title="Tempo",
        description="Steady",
        starts_at=STARTED,
        ends_at=ENDED,
        tss=40.0,
        sport_type=SportType.CYCLING,
    ),
    "CustomWorkout": CUSTOM,
    "FavoriteWorkout": FavoriteWorkout(id="workout-1", title="Tempo"),
    "LoginResult": LoginResult(whoosh_id="whoosh-1"),
    "PowerPassport": PowerPassport(
        seconds_6=780.0,
        seconds_30=500.0,
        minutes_3=320.0,
        minutes_12=280.0,
    ),
    "Profile": Profile(
        weight_kg=72.5,
        height_cm=178.0,
        ftp_watts=240.0,
        max_power_watts=800.0,
        max_heart_rate_bpm=180.0,
        first_name="HiddenFirst",
        last_name="HiddenLast",
        birth_date=date(1990, 1, 2),
        gender=Gender.MALE,
        level=10,
        xp=1200,
        coins=3,
        gems=1,
        best_power=BestPower(seconds_5=800.0),
        power_passport=PowerPassport(seconds_6=780.0),
        totals=ProfileTotals(
            distance_km=100.0,
            ride_time=timedelta(hours=4),
            elevation_m=1500.0,
            calories_kcal=2400.0,
        ),
    ),
    "ProfileTotals": ProfileTotals(
        distance_km=100.0,
        ride_time=timedelta(hours=4),
        elevation_m=1500.0,
        calories_kcal=2400.0,
    ),
    "Route": Route(
        id="route-1",
        name="Loop",
        world="World",
        distance_km=20.0,
        elevation_m=300.0,
        difficulty=2,
        type=RouteType.CIRCUIT,
        description="Flat",
        available_for_free_ride=True,
        segments=(SEGMENT,),
    ),
    "RouteSegment": SEGMENT,
    "Workout": WORKOUT,
    "WorkoutMessage": MESSAGE,
    "WorkoutStep": STEP,
    "ZwoWorkout": ZwoWorkout(
        title="Zwo tempo",
        description="Steady",
        steps=(STEP,),
    ),
}


def _public_models() -> list[str]:
    names: list[str] = []
    for name in mywhoosh_api_client.__all__:
        obj = getattr(mywhoosh_api_client, name)
        if isinstance(obj, type) and issubclass(obj, BaseModel) and obj is not BaseModel:
            names.append(name)
    return names


def test_every_public_model_has_a_roundtrip_example() -> None:
    public = set(_public_models())
    assert public == set(EXAMPLES)
    assert "Session" in mywhoosh_api_client.__all__
    assert "LoginResult" in EXAMPLES


@pytest.mark.parametrize("name", sorted(EXAMPLES))
def test_public_model_roundtrip(name: str) -> None:
    model = EXAMPLES[name]
    restored = type(model).model_validate(model.model_dump())
    assert restored == model
    restored_json = type(model).model_validate_json(model.model_dump_json())
    assert restored_json == model


@pytest.mark.parametrize("name", sorted(EXAMPLES))
def test_public_model_str_equals_repr(name: str) -> None:
    model = EXAMPLES[name]
    assert str(model) == repr(model)
    assert repr(model).startswith(f"{type(model).__name__}(")


def test_hidden_model_fields_stay_out_of_str() -> None:
    profile = EXAMPLES["Profile"]
    activity = EXAMPLES["Activity"]
    summary = EXAMPLES["ActivitySummary"]
    login_result = EXAMPLES["LoginResult"]
    assert str(profile) == "Profile()"
    assert "HiddenFirst" not in str(profile)
    assert str(activity) == "Activity(id='activity-1')"
    assert "file-1" not in str(activity)
    assert str(summary) == "ActivitySummary()"
    assert "190.0" not in str(summary)
    assert "file-1" not in str(summary)
    assert str(login_result) == "LoginResult()"
    assert "whoosh-1" not in str(login_result)


def test_activity_accepts_timedelta_and_iso_duration() -> None:
    constructed = Activity(id="x", duration=timedelta(hours=1))
    assert constructed.duration == timedelta(hours=1)
    dumped = ACTIVITY.model_dump()
    assert Activity.model_validate(dumped) == ACTIVITY
    assert Activity.model_validate_json(ACTIVITY.model_dump_json()) == ACTIVITY
    iso = Activity.model_validate({"id": "x", "duration": "PT1H2.000003S"})
    assert iso.duration == DURATION


def test_activity_rejects_negative_duration() -> None:
    with pytest.raises(ValidationError, match="invalid duration"):
        Activity(id="x", duration=timedelta(seconds=-1))
    with pytest.raises(ValidationError, match="invalid duration"):
        Activity.model_validate({"id": "x", "duration": "-PT1H"})
