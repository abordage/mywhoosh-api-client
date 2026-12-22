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
)
from mywhoosh_api_client._models import Activity, ActivityPage, LoginResult
from mywhoosh_api_client._session import FileSessionStore, Session, SessionStore

__all__ = [
    "APIError",
    "Activity",
    "ActivityPage",
    "AuthenticationError",
    "Client",
    "DeviceTrustError",
    "FileSessionStore",
    "LoginResult",
    "MyWhooshError",
    "RateLimitError",
    "ResponseError",
    "Session",
    "SessionBusyError",
    "SessionStore",
    "SessionStoreError",
    "TransportError",
    "__version__",
]

__version__ = version("mywhoosh-api-client")
