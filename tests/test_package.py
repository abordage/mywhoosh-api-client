import inspect
import tomllib
from pathlib import Path

import mywhoosh_api_client
from mywhoosh_api_client import (
    APIError,
    AuthenticationError,
    DeviceTrustError,
    MyWhooshError,
    RateLimitError,
    RequestRefusedError,
    ResponseError,
    SessionBusyError,
    SessionStoreError,
    TransportError,
    WorkoutNotFoundError,
    WriteOutcomeUnknownError,
)

PUBLIC = {
    "APIError",
    "Achievement",
    "AchievementCategory",
    "Activity",
    "ActivityPage",
    "ActivitySummary",
    "AuthenticationError",
    "BestPower",
    "Cache",
    "CalendarEntry",
    "CalendarEntryState",
    "CalendarEntryType",
    "Client",
    "CustomWorkout",
    "DeviceTrustError",
    "FavoriteWorkout",
    "FileCache",
    "FileSessionStore",
    "Gender",
    "LoginResult",
    "MemorySessionStore",
    "MyWhooshError",
    "PowerPassport",
    "Profile",
    "ProfileTotals",
    "RateLimitError",
    "RequestRefusedError",
    "Route",
    "RouteSegment",
    "RouteSegmentType",
    "RouteType",
    "ResponseError",
    "Session",
    "SessionBusyError",
    "SessionStore",
    "SessionStoreError",
    "SportType",
    "TransportError",
    "Workout",
    "WorkoutMessage",
    "WorkoutNotFoundError",
    "WorkoutStep",
    "WorkoutStepType",
    "WriteOutcomeUnknownError",
    "ZwoWorkout",
    "format_zwo",
    "parse_zwo",
    "__version__",
}


def test_version_is_exposed() -> None:
    project = tomllib.loads(
        (Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    )
    assert mywhoosh_api_client.__version__ == project["project"]["version"]


def test_public_api_matches_all() -> None:
    assert set(mywhoosh_api_client.__all__) == PUBLIC
    for name in mywhoosh_api_client.__all__:
        assert hasattr(mywhoosh_api_client, name)


def test_public_classes_and_methods_have_docstrings() -> None:
    for name in mywhoosh_api_client.__all__:
        obj = getattr(mywhoosh_api_client, name)
        if not inspect.isclass(obj):
            continue
        assert obj.__doc__
        for attr_name, attr in vars(obj).items():
            if attr_name.startswith("_"):
                continue
            if inspect.isfunction(attr):
                assert attr.__doc__


def test_errors_share_one_base() -> None:
    assert issubclass(AuthenticationError, MyWhooshError)
    assert issubclass(DeviceTrustError, AuthenticationError)
    assert issubclass(SessionBusyError, AuthenticationError)
    assert issubclass(SessionStoreError, MyWhooshError)
    assert issubclass(APIError, MyWhooshError)
    assert issubclass(RateLimitError, APIError)
    assert issubclass(TransportError, MyWhooshError)
    assert issubclass(RequestRefusedError, MyWhooshError)
    assert issubclass(ResponseError, MyWhooshError)
    assert issubclass(WorkoutNotFoundError, MyWhooshError)
    assert issubclass(WriteOutcomeUnknownError, MyWhooshError)
    assert not issubclass(WriteOutcomeUnknownError, TransportError)
    assert not issubclass(WriteOutcomeUnknownError, APIError)
    assert not issubclass(WriteOutcomeUnknownError, ResponseError)
    assert not issubclass(WriteOutcomeUnknownError, RequestRefusedError)
    assert not issubclass(RequestRefusedError, ResponseError)
