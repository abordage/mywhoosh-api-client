# Errors and retries

## Exceptions

| Exception | When it is raised | What the caller should do |
| --- | --- | --- |
| `AuthenticationError` | Login failed, the stored token was rejected with HTTP 401, a profile token was rejected with HTTP 426, or the session has no token or `whoosh_id` | Log in again with the official app closed |
| `DeviceTrustError` | The device must be approved by email | Approve the device from the email, then log in again with the same store |
| `SessionBusyError` | The account already has an open session | Close the official app, wait, then log in again |
| `SessionStoreError` | The session file could not be read or written | Fix the path or the file mode, then retry |
| `APIError` | The server returned an unsuccessful HTTP status. HTTP 426 on login, activities or FIT stays `APIError`. HTTP 426 on a profile call after a new login also stays `APIError` | Inspect `status_code`. For a profile write, read the profile again if the outcome is unknown |
| `RateLimitError` | HTTP 429 after the allowed attempts, HTTP 429 on the profile `PUT`, or a retry wait that would exceed 60 seconds, including after HTTP 503 | Wait if `retry_after` is set. Then retry a read. After `update_profile`, read the profile again |
| `TransportError` | Timeout, a dropped connection, or a call on a closed client | Open a new client if this one is closed. Retry a read. After `update_profile`, read the profile again |
| `ResponseError` | The body could not be parsed, or a profile update was not confirmed | Do not retry blindly. Read the profile again after a write |
| `ValueError` | A public argument is invalid | Fix the argument. The message names the argument and does not include the value |

`DeviceTrustError` and `SessionBusyError` are subclasses of
`AuthenticationError`. `RateLimitError` is a subclass of `APIError`. All of
these except `ValueError` are subclasses of `MyWhooshError`.

`retry_after` on `RateLimitError` may be `None`.

The README example catches `AuthenticationError` around `list_activities`.
The same catch works for a rejected profile token.

## Retries

The HTTP method does not choose retries. Each operation has its own rule.

| Operation | Retries |
| --- | --- |
| `login` | HTTP 429 only, up to 3 attempts |
| `list_activities`, `iter_activities`, `get_profile`, profile reads inside `update_profile` | HTTP 429, HTTP 503, timeout and connection errors, up to 3 attempts |
| `download_fit` address request and FIT file `GET` | HTTP 429, HTTP 503, timeout and connection errors, up to 3 attempts |
| Profile `PUT` | Exactly one send |

The 60 second limit is the sum of waits across all attempts of one request,
not the length of one wait. `Retry-After` is honoured when the sum still fits
that limit.

On HTTP 401 the client does not log in again unless `reauth_on_401=True`.
Details are in [sessions](sessions.md).
