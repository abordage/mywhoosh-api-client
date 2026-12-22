"""Parse a player-data response into Profile. Values stay out of errors."""

from __future__ import annotations

import copy
import json
import math
from datetime import date, timedelta

from mywhoosh_api_client._errors import ResponseError
from mywhoosh_api_client._models import BestPower, Gender, PowerPassport, Profile, ProfileTotals

PROFILE_PATH = "/http-service/v1/player/player-data"
PROFILE_ACTION = 1052
PROFILE_WRITE_ACTION = 1051
_PROFILE_TOP_LEVEL = frozenset({"PlayerDataStruct", "PlayerGameData"})
_UPDATE_TOLERANCE = 0.001

_BEST_POWER = (
    ("BestPower5Second", "seconds_5"),
    ("BestPower30Second", "seconds_30"),
    ("BestPower1Minute", "minutes_1"),
    ("BestPower3Minute", "minutes_3"),
    ("BestPower5Minute", "minutes_5"),
    ("BestPower12Minute", "minutes_12"),
    ("BestPower20Minute", "minutes_20"),
    ("BestPower30Minute", "minutes_30"),
    ("BestPower60Minute", "minutes_60"),
)
_PASSPORT = (
    ("Power6Second", "seconds_6"),
    ("Power30Second", "seconds_30"),
    ("Power3Minute", "minutes_3"),
    ("Power12Minute", "minutes_12"),
)


def parse_profile(payload: dict[str, object]) -> Profile:
    """Return Profile from a player-data body."""
    data = payload.get("PlayerDataStruct")
    if not isinstance(data, dict):
        raise ResponseError("profile response is incomplete: PlayerDataStruct")
    profile = data.get("PlayerProfileStruct")
    personal = data.get("PlayerPersonalStruct")
    if not isinstance(profile, dict):
        raise ResponseError("profile response is incomplete: PlayerProfileStruct")
    if not isinstance(personal, dict):
        raise ResponseError("profile response is incomplete: PlayerPersonalStruct")
    passport_raw = personal.get("AlltimePowerpassport")
    if passport_raw is None:
        passport: dict[str, object] = {}
    elif isinstance(passport_raw, dict):
        passport = passport_raw
    else:
        raise ResponseError("profile response is incomplete: power_passport")
    return Profile(
        weight_kg=_measure(profile, "Weight", "weight_kg"),
        height_cm=_measure(profile, "HeightCm", "height_cm"),
        ftp_watts=_measure(personal, "FtpPlayer", "ftp_watts"),
        max_power_watts=_measure(personal, "MaxPower", "max_power_watts"),
        max_heart_rate_bpm=_measure(personal, "MaxHeartRate", "max_heart_rate_bpm"),
        first_name=_text(profile, "PlayerFirstName", "first_name"),
        last_name=_text(profile, "PlayerLastName", "last_name"),
        birth_date=_birth_date(personal),
        gender=_gender(profile),
        level=_count(personal, "PlayerLevel", "level"),
        xp=_count(personal, "PlayerXP", "xp"),
        coins=_count(personal, "Coins", "coins"),
        gems=_count(personal, "Gems", "gems"),
        best_power=BestPower(
            **{
                public: _measure(personal, server, f"best_power.{public}")
                for server, public in _BEST_POWER
            }
        ),
        power_passport=PowerPassport(
            **{
                public: _measure(passport, server, f"power_passport.{public}")
                for server, public in _PASSPORT
            }
        ),
        totals=ProfileTotals(
            distance_km=_total(personal, "TotalKilometers", "totals.distance_km"),
            ride_time=_ride_time(personal),
            elevation_m=_total(personal, "TotalElevation", "totals.elevation_m"),
            calories_kcal=_total(personal, "TotalCaloriesBurn", "totals.calories_kcal"),
        ),
    )


def _missing(container: dict[str, object], key: str) -> bool:
    return key not in container or container[key] is None


def _number(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ResponseError(f"profile response is incomplete: {name}")
    number: float | None = None
    try:
        number = float(value)
    except OverflowError:
        number = None
    if number is None or not math.isfinite(number) or number < 0:
        raise ResponseError(f"profile response is incomplete: {name}")
    return number


def _measure(container: dict[str, object], key: str, name: str) -> float | None:
    if _missing(container, key):
        return None
    number = _number(container[key], name)
    if number == 0:
        return None
    return number


def _total(container: dict[str, object], key: str, name: str) -> float | None:
    if _missing(container, key):
        return None
    return _number(container[key], name)


def _ride_time(personal: dict[str, object]) -> timedelta | None:
    if _missing(personal, "TotalRideTime"):
        return None
    seconds = _number(personal["TotalRideTime"], "totals.ride_time")
    duration: timedelta | None = None
    try:
        duration = timedelta(seconds=seconds)
    except OverflowError:
        duration = None
    if duration is None:
        raise ResponseError("profile response is incomplete: totals.ride_time")
    return duration


def _text(container: dict[str, object], key: str, name: str) -> str | None:
    if _missing(container, key):
        return None
    value = container[key]
    if not isinstance(value, str):
        raise ResponseError(f"profile response is incomplete: {name}")
    if value == "":
        return None
    return value


def _count(personal: dict[str, object], key: str, name: str) -> int | None:
    if _missing(personal, key):
        return None
    value = personal[key]
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ResponseError(f"profile response is incomplete: {name}")
    return value


def _gender(profile: dict[str, object]) -> Gender | None:
    if _missing(profile, "Gender"):
        return None
    value = profile["Gender"]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ResponseError("profile response is incomplete: gender")
    if value == 0:
        return Gender.MALE
    if value == 1:
        return Gender.FEMALE
    return Gender.UNKNOWN


def _birth_date(personal: dict[str, object]) -> date | None:
    parts: list[int] = []
    for key, name in (
        ("DobDayId", "birth_date"),
        ("DobMonthId", "birth_date"),
        ("DobYearId", "birth_date"),
    ):
        if _missing(personal, key):
            return None
        value = personal[key]
        if isinstance(value, bool) or not isinstance(value, int):
            raise ResponseError(f"profile response is incomplete: {name}")
        if value == 0:
            return None
        if value < 0:
            raise ResponseError(f"profile response is incomplete: {name}")
        parts.append(value)
    day, month, year = parts
    parsed: date | None = None
    try:
        parsed = date(year, month, day)
    except (OverflowError, ValueError):
        parsed = None
    if parsed is None:
        raise ResponseError("profile response is incomplete: birth_date")
    return parsed


def require_writable_profile(payload: dict[str, object]) -> None:
    """Reject a profile body that cannot be written back without losing keys."""
    if set(payload) != _PROFILE_TOP_LEVEL:
        raise ResponseError("profile response is incomplete: top-level keys")
    if not isinstance(payload.get("PlayerDataStruct"), dict):
        raise ResponseError("profile response is incomplete: PlayerDataStruct")
    if not isinstance(payload.get("PlayerGameData"), dict):
        raise ResponseError("profile response is incomplete: PlayerGameData")


def profile_already_matches(
    profile: Profile,
    *,
    ftp_watts: float | None,
    weight_kg: float | None,
    height_cm: float | None,
) -> bool:
    """Return whether the requested fields already match within the write tolerance."""
    return (
        unconfirmed_field(profile, ftp_watts=ftp_watts, weight_kg=weight_kg, height_cm=height_cm)
        is None
    )


def unconfirmed_field(
    profile: Profile,
    *,
    ftp_watts: float | None,
    weight_kg: float | None,
    height_cm: float | None,
) -> str | None:
    """Return the first requested field that the confirmed profile does not match."""
    checks = (
        ("ftp_watts", ftp_watts, profile.ftp_watts),
        ("weight_kg", weight_kg, profile.weight_kg),
        ("height_cm", height_cm, profile.height_cm),
    )
    for name, expected, actual in checks:
        if expected is None:
            continue
        if actual is None or abs(actual - expected) > _UPDATE_TOLERANCE:
            return name
    return None


def changed_profile_payload(
    payload: dict[str, object],
    *,
    ftp_watts: float | None,
    weight_kg: float | None,
    height_cm: float | None,
) -> dict[str, object]:
    """Copy the raw profile and change only the requested fields."""
    changed = copy.deepcopy(payload)
    data = changed["PlayerDataStruct"]
    if not isinstance(data, dict):
        raise ResponseError("profile response is incomplete: PlayerDataStruct")
    profile = data.get("PlayerProfileStruct")
    personal = data.get("PlayerPersonalStruct")
    if not isinstance(profile, dict) or not isinstance(personal, dict):
        raise ResponseError("profile response is incomplete: PlayerDataStruct")
    if weight_kg is not None:
        profile["Weight"] = weight_kg
    if height_cm is not None:
        profile["HeightCm"] = height_cm
    if ftp_watts is not None:
        personal["FtpPlayer"] = ftp_watts
    return changed


def player_data_text(payload: dict[str, object]) -> str:
    """Serialize the two profile objects for the write body."""
    body = {
        "PlayerDataStruct": payload["PlayerDataStruct"],
        "PlayerGameData": payload["PlayerGameData"],
    }
    encoded: str | None = None
    failed = False
    try:
        encoded = json.dumps(body, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError):
        failed = True
    if failed or encoded is None:
        raise ResponseError("profile update body is not valid JSON") from None
    return encoded
