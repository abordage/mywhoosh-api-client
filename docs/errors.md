# Errors and retries

## Exceptions

| Exception | When it is raised | What the caller should do |
| --- | --- | --- |
| `AuthenticationError` | Login failed, a rejected token, a rejected refresh token, a failed automatic login, or the session has no token, refresh token or `whoosh_id` | Correct the password or approve the device, then call `login()` or create a new `Client` with the official app closed |
| `DeviceTrustError` | The device must be approved by email | Approve the device from the email, then log in again with the same store |
| `SessionBusyError` | The account already has an open session | Close the official app, wait, then log in again |
| `SessionStoreError` | The session file could not be read or written | Fix the path or the file mode, then retry |
| `APIError` | The server returned an unsuccessful HTTP status | Inspect `status_code`. `delete_calendar_entry` does not raise it for an entry that is already gone |
| `RateLimitError` | HTTP 429 after the allowed attempts, HTTP 429 on a write, or a retry wait that would exceed 60 seconds, including after HTTP 503 | Wait if `retry_after` is set. Then retry a read. A write that raised this error was not applied and can be retried |
| `TransportError` | A read timed out or dropped, a write request was not sent, or the client is closed | Open a new client if this one is closed. Retry a read. A write that raised this error was not sent and can be retried |
| `RequestRefusedError` | The server read the request and refused it in the body: `error` true, `status` false or `code` not 200 on a read; body code 400-499 on a write; `delete_custom_workout` refused because the workout is used in a plan | Do not retry blindly. Inspect `code`. After a refused custom workout delete, remove the workout from the plan first |
| `ResponseError` | A response to a read could not be parsed, including a read that a write method makes before the write | Do not retry blindly |
| `WriteOutcomeUnknownError` | A write was sent, but it is unknown whether the server applied it, or `delete_custom_workout` could not confirm that the workout is gone | See [Unknown write outcome](#unknown-write-outcome) |
| `WorkoutNotFoundError` | `update_custom_workout` did not find the workout in the current list | Call `list_custom_workouts`. The write is not sent |
| `ValueError` | A public argument is invalid, or `parse_zwo` or `format_zwo` cannot convert the workout | Fix the argument or the file. The message names the argument or the element and does not include the value, title, description or message text |

`DeviceTrustError` and `SessionBusyError` are subclasses of `AuthenticationError`. `RateLimitError` is a subclass of `APIError`. All of these except `ValueError` are subclasses of `MyWhooshError`. `RequestRefusedError.code` is the body code, or `None` when the body has no integer code.

`retry_after` on `RateLimitError` may be `None`.

A rejected token raises `AuthenticationError`. After automatic login, a repeated rejection may raise `APIError`.

`WriteOutcomeUnknownError.__cause__` is the library error that reported the failure. For `APIError` that cause has `status_code`. For `RequestRefusedError` that cause has `code`.

## Unknown write outcome

A write that was not sent raises `TransportError`. HTTP 429 on a write raises `RateLimitError`. Other HTTP 3xx and 4xx raise `APIError`. A body code 400-499, except 401, raises `RequestRefusedError` because the server refused the write. `delete_custom_workout` also raises `RequestRefusedError` when HTTP 200 carries `"error": true`.

A write body that could not be parsed raises `WriteOutcomeUnknownError`. A write body with `"error": true`, `status` false or a code other than 200 outside 400-499 raises `WriteOutcomeUnknownError` whose cause is `RequestRefusedError`.

If the write was sent and the result is unknown, the method raises `WriteOutcomeUnknownError`. `update_profile`, `add_favorite_workout` and `remove_favorite_workout` also raise it when the confirming read failed or returned other values. `delete_custom_workout` also raises it when the confirming list read failed or the workout is still present after the waits:

- `schedule_workout` and `create_custom_workout`: first read `list_calendar` or `list_custom_workouts`. A blind retry creates a second record.
- `update_profile`, `add_favorite_workout`, `remove_favorite_workout`, `update_custom_workout`, `delete_custom_workout` and `delete_calendar_entry`: call the same method again with the same arguments. The result is the same.

## Retries

| Operation | Retries |
| --- | --- |
| `login`, `refresh_session` | HTTP 429 only, up to 3 attempts |
| `list_activities`, `iter_activities`, `get_activity_summary`, `list_calendar`, `list_favorite_workouts`, `list_workouts`, `list_custom_workouts`, `list_routes`, `list_achievements`, `get_profile`, `get_free_workout_slots`, profile reads inside `update_profile` | HTTP 429, HTTP 503, timeout and connection errors, up to 3 attempts |
| `download_fit` address request, FIT file download and catalog ZIP download | HTTP 429, HTTP 503, timeout and connection errors, up to 3 attempts |
| `update_profile`, `schedule_workout`, `delete_calendar_entry`, `add_favorite_workout`, `remove_favorite_workout`, `create_custom_workout`, `update_custom_workout`, `delete_custom_workout` | A write is not repeated after a timeout, a dropped connection, HTTP 429 or a 5xx response. When the client was created with `username` and `password`, it is sent once more after a rejected token, because the server did not apply the first one. Favorite writes and `update_custom_workout` start that retry from the read. A rejected token on the confirming list read of `delete_custom_workout` retries that read and does not send the delete again |

The 60 second limit is the sum of waits across all attempts of one request, not the length of one wait. `Retry-After` is honoured when the sum still fits that limit.

Re-login after a rejected token is described in [sessions](sessions.md).
