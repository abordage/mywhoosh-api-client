# Errors and retries

## Exceptions

| Exception | When it is raised | What the caller should do |
| --- | --- | --- |
| `AuthenticationError` | Login failed, a rejected token, a failed automatic login, or the session has no token or `whoosh_id` | Correct the password or approve the device, then call `login()` or create a new `Client` with the official app closed |
| `DeviceTrustError` | The device must be approved by email | Approve the device from the email, then log in again with the same store |
| `SessionBusyError` | The account already has an open session | Close the official app, wait, then log in again |
| `SessionStoreError` | The session file could not be read or written | Fix the path or the file mode, then retry |
| `APIError` | The server returned an unsuccessful HTTP status | Inspect `status_code`. `delete_calendar_entry` does not raise it for an entry that is already gone |
| `RateLimitError` | HTTP 429 after the allowed attempts, HTTP 429 on a write, or a retry wait that would exceed 60 seconds, including after HTTP 503 | Wait if `retry_after` is set. Then retry a read. A write that raised this error was not applied and can be retried |
| `TransportError` | A read timed out or dropped, a write request was not sent, or the client is closed | Open a new client if this one is closed. Retry a read. A write that raised this error was not sent and can be retried |
| `ResponseError` | A read body could not be parsed, a write was refused with body code 400-499, or `delete_custom_workout` was refused because the workout is used in a plan | Do not retry blindly. Fix the request if the server named a refusal. After a refused custom workout delete, remove the workout from the plan first |
| `WriteOutcomeUnknownError` | A write was sent, but it is unknown whether the server applied it | See [Unknown write outcome](#unknown-write-outcome) |
| `WorkoutNotFoundError` | `update_custom_workout` did not find the workout in the current list | Wait a few seconds after `create_custom_workout`, then call `list_custom_workouts`. The write is not sent |
| `ValueError` | A public argument is invalid | Fix the argument. The message names the argument and does not include the value |

`DeviceTrustError` and `SessionBusyError` are subclasses of `AuthenticationError`. `RateLimitError` is a subclass of `APIError`. All of these except `ValueError` are subclasses of `MyWhooshError`.

`retry_after` on `RateLimitError` may be `None`.

A rejected token raises `AuthenticationError`. After automatic login, a repeated rejection may raise `APIError`.

`WriteOutcomeUnknownError.__cause__` is the library error that reported the failure. For `APIError` that cause has `status_code`.

## Unknown write outcome

A write that was not sent raises `TransportError`. HTTP 429 on a write raises `RateLimitError`. Other HTTP 3xx and 4xx raise `APIError`. A body code 400-499, except 401, raises `ResponseError` because the server refused the write. `delete_custom_workout` also raises `ResponseError` when HTTP 200 carries `"error": true`.

If the write was sent and the result is unknown, the method raises `WriteOutcomeUnknownError`:

- `schedule_workout` and `create_custom_workout`: first read `list_calendar`, or after a few seconds `list_custom_workouts`. A blind retry creates a second record.
- `update_profile`, `add_favorite_workout`, `remove_favorite_workout`, `update_custom_workout`, `delete_custom_workout` and `delete_calendar_entry`: call the same method again with the same arguments. The result is the same. Right after a custom workout write, `update_custom_workout` can still raise `WorkoutNotFoundError` until the list is rebuilt.

## Retries

| Operation | Retries |
| --- | --- |
| `login` | HTTP 429 only, up to 3 attempts |
| `list_activities`, `iter_activities`, `list_calendar`, `list_favorite_workouts`, `list_workouts`, `list_custom_workouts`, `list_routes`, `list_achievements`, `get_profile`, `get_free_workout_slots`, profile reads inside `update_profile` | HTTP 429, HTTP 503, timeout and connection errors, up to 3 attempts |
| Custom workout archive download inside `list_custom_workouts`, `create_custom_workout` and `update_custom_workout` | HTTP 404: wait 0.5, 1, 2 and 4 seconds, read the list again and download the new archive, up to 5 attempts. If HTTP 404 remains, retry the read later |
| `download_fit` address request, FIT file download, catalog ZIP download and custom workout ZIP download | HTTP 429, HTTP 503, timeout and connection errors, up to 3 attempts |
| `update_profile`, `schedule_workout`, `delete_calendar_entry`, `add_favorite_workout`, `remove_favorite_workout`, `create_custom_workout`, `update_custom_workout`, `delete_custom_workout` | A write is not repeated after a timeout, a dropped connection, HTTP 429 or a 5xx response. When the client was created with `username` and `password`, it is sent once more after a rejected token, because the server did not apply the first one. Favorite writes and `update_custom_workout` start that retry from the read |

The 60 second limit is the sum of waits across all attempts of one request, not the length of one wait. `Retry-After` is honoured when the sum still fits that limit.

Re-login after a rejected token is described in [sessions](sessions.md).
