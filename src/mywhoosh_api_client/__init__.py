"""Unofficial client for a MyWhoosh account."""

from importlib.metadata import version

from mywhoosh_api_client._client import Client, Response
from mywhoosh_api_client._errors import (
    APIError,
    AuthenticationError,
    MyWhooshError,
    RateLimitError,
    SessionBusyError,
    TokenStoreError,
    TransportError,
)
from mywhoosh_api_client._tokens import FileTokenStore, TokenStore

__all__ = [
    "APIError",
    "AuthenticationError",
    "Client",
    "FileTokenStore",
    "MyWhooshError",
    "RateLimitError",
    "Response",
    "SessionBusyError",
    "TokenStore",
    "TokenStoreError",
    "TransportError",
    "__version__",
]

__version__ = version("mywhoosh-api-client")
