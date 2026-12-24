"""Exception hierarchy. Messages must not contain passwords, tokens or device ids."""


class MyWhooshError(Exception):
    """Base error for this library."""


class AuthenticationError(MyWhooshError):
    """Login failed, the stored token was rejected, or automatic login failed."""


class DeviceTrustError(AuthenticationError):
    """Login needs the device to be approved by email."""


class SessionBusyError(AuthenticationError):
    """The account already has an open session."""


class SessionStoreError(MyWhooshError):
    """The session could not be read or written."""


class APIError(MyWhooshError):
    """The server returned an unsuccessful HTTP status."""

    def __init__(self, message: str, *, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


class RateLimitError(APIError):
    """The server asked the client to wait longer than the retry limit."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int,
        retry_after: float | None,
    ) -> None:
        super().__init__(message, status_code=status_code)
        self.retry_after = retry_after


class TransportError(MyWhooshError):
    """The request failed before a usable HTTP response arrived."""


class RequestRefusedError(MyWhooshError):
    """The server read the request and refused it in the response body."""

    def __init__(self, message: str, *, code: int | None) -> None:
        super().__init__(message)
        self.code = code


class ResponseError(MyWhooshError):
    """The server returned a response that could not be parsed."""


class WriteOutcomeUnknownError(MyWhooshError):
    """A write was sent, but it is unknown whether the server applied it."""


class WorkoutNotFoundError(MyWhooshError):
    """The custom workout is not in the current list."""


class TokenRejectedError(Exception):
    """Internal signal that the stored token was rejected."""

    def __init__(
        self,
        error: MyWhooshError,
        *,
        retry_error: MyWhooshError | None = None,
    ) -> None:
        super().__init__()
        self.error = error
        self.retry_error = error if retry_error is None else retry_error
