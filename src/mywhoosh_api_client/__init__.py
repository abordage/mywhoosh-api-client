"""Unofficial client for a MyWhoosh account."""

from importlib.metadata import version

from mywhoosh_api_client.errors import (
    AuthenticationError,
    MyWhooshError,
    SessionBusyError,
    TokenStoreError,
)
from mywhoosh_api_client.tokens import FileTokenStore, TokenStore

__all__ = [
    "AuthenticationError",
    "FileTokenStore",
    "MyWhooshError",
    "SessionBusyError",
    "TokenStore",
    "TokenStoreError",
    "__version__",
]

__version__ = version("mywhoosh-api-client")
