"""Exception hierarchy. Messages must not contain passwords or tokens."""


class MyWhooshError(Exception):
    """Base error for this library."""


class AuthenticationError(MyWhooshError):
    """Login failed or the stored token was rejected."""


class SessionBusyError(MyWhooshError):
    """The account already has an open session."""


class TokenStoreError(MyWhooshError):
    """The token could not be read or written."""
