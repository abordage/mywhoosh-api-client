"""Unofficial client for a MyWhoosh account."""

from importlib.metadata import version

from mywhoosh_api_client._client import Client
from mywhoosh_api_client._errors import (
    APIError,
    AuthenticationError,
    DeviceTrustError,
    MyWhooshError,
    RateLimitError,
    ResponseError,
    SessionBusyError,
    SessionStoreError,
    TransportError,
    WorkoutNotFoundError,
)
from mywhoosh_api_client._models import (
    Activity,
    ActivityPage,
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
    SportType,
    Workout,
    WorkoutMessage,
    WorkoutStep,
    WorkoutStepType,
)
from mywhoosh_api_client._session import FileSessionStore, Session, SessionStore

__all__ = [
    "APIError",
    "Activity",
    "ActivityPage",
    "AuthenticationError",
    "BestPower",
    "CalendarEntry",
    "CalendarEntryState",
    "CalendarEntryType",
    "Client",
    "CustomWorkout",
    "DeviceTrustError",
    "FavoriteWorkout",
    "FileSessionStore",
    "Gender",
    "LoginResult",
    "MyWhooshError",
    "PowerPassport",
    "Profile",
    "ProfileTotals",
    "RateLimitError",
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
    "__version__",
]

__version__ = version("mywhoosh-api-client")
