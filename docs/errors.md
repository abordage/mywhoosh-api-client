# Errors and retries

## Exceptions

| Exception | When it is raised | What the caller should do |
| --- | --- | --- |
| `AuthenticationError` | Login failed, or the stored token was rejected | Log in again with the official app closed |
| `DeviceTrustError` | The device must be approved by email | Approve the device from the email, then log in again with the same store |
| `SessionBusyError` | The account already has an open session | Close the official app, wait, then log in again |
| `SessionStoreError` | The session file could not be read or written | Fix the path or the file mode, then retry |
| `APIError` | The server returned an unsuccessful HTTP status | Inspect `status_code`. For profile write, read the profile again if the outcome is unknown |
| `RateLimitError` | HTTP 429 continued past the retry limit | Wait for `retry_after`, then retry the read |
| `TransportError` | Timeout or a dropped connection | Retry a read. After `update_profile`, read the profile again |
| `ResponseError` | The body could not be parsed, or a profile update was not confirmed | Do not retry blindly. Read the profile again after a write |
| `ValueError` | A public argument is invalid | Fix the argument. The message names the argument and does not include the value |

`DeviceTrustError` and `SessionBusyError` are subclasses of
`AuthenticationError`. `RateLimitError` is a subclass of `APIError`. All of
these except `ValueError` are subclasses of `MyWhooshError`.

## Retries

The HTTP method does not choose retries. Each operation has its own rule.

| Operation | Retries |
| --- | --- |
| `login` | HTTP 429 only, up to 3 attempts |
| `list_activities`, `iter_activities`, `get_profile`, profile reads inside `update_profile` | HTTP 429, HTTP 503, timeout and connection errors, up to 3 attempts |
| FIT file `GET` | HTTP 429, HTTP 503, timeout and connection errors, up to 3 attempts |
| Profile `PUT` | Exactly one send |

A wait longer than 60 seconds is not taken. `Retry-After` is honoured when it
fits that limit.

On HTTP 401 the client does not log in again unless `reauth_on_401=True`.
Details are in
[sessions](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/sessions.md).
