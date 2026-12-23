# Errors and retries

## Exceptions

| Exception | When it is raised | What the caller should do |
| --- | --- | --- |
| `AuthenticationError` | Login failed, a rejected token, a failed automatic login, or the session has no token or `whoosh_id` | Correct the password or approve the device, then call `login()` or create a new `Client` with the official app closed |
| `DeviceTrustError` | The device must be approved by email | Approve the device from the email, then log in again with the same store |
| `SessionBusyError` | The account already has an open session | Close the official app, wait, then log in again |
| `SessionStoreError` | The session file could not be read or written | Fix the path or the file mode, then retry |
| `APIError` | The server returned an unsuccessful HTTP status | Inspect `status_code`. For a profile write, read the profile again if the outcome is unknown. For a calendar write, read the calendar again if the outcome is unknown. For a favorite write, call `list_favorite_workouts` if the outcome is unknown. For a custom workout write, call `list_custom_workouts` after a few seconds if the outcome is unknown. `delete_calendar_entry` does not raise it for an entry that is already gone |
| `RateLimitError` | HTTP 429 after the allowed attempts, HTTP 429 on a profile, calendar, favorite or custom workout write, or a retry wait that would exceed 60 seconds, including after HTTP 503 | Wait if `retry_after` is set. Then retry a read. After `update_profile`, read the profile again. After a calendar write, read the calendar again. After a favorite write, call `list_favorite_workouts`. After a custom workout write, call `list_custom_workouts` after a few seconds |
| `TransportError` | Timeout, a dropped connection, or a call on a closed client | Open a new client if this one is closed. Retry a read. After `update_profile`, read the profile again. After a calendar write, read the calendar again. After a favorite write, call `list_favorite_workouts`. After a custom workout write, call `list_custom_workouts` after a few seconds |
| `ResponseError` | The body could not be parsed, a required activity field is invalid, or a profile or favorite update was not confirmed | Do not retry blindly. Read the profile again after a profile write. Read the calendar again after a calendar write. Call `list_favorite_workouts` after a favorite write. After a custom workout write, call `list_custom_workouts` after a few seconds |
| `WorkoutNotFoundError` | `update_custom_workout` did not find the workout in the current list | Wait a few seconds after `create_custom_workout`, then call `list_custom_workouts`. The write is not sent |
| `ValueError` | A public argument is invalid | Fix the argument. The message names the argument and does not include the value |

`DeviceTrustError` and `SessionBusyError` are subclasses of `AuthenticationError`. `RateLimitError` is a subclass of `APIError`. All of these except `ValueError` are subclasses of `MyWhooshError`.

`retry_after` on `RateLimitError` may be `None`.

A rejected token raises `AuthenticationError`. After automatic login, a repeated rejection may raise `APIError`.

## Retries

| Operation | Retries |
| --- | --- |
| `login` | HTTP 429 only, up to 3 attempts |
| `list_activities`, `iter_activities`, `list_calendar`, `list_favorite_workouts`, `list_workouts`, `list_custom_workouts`, `get_profile`, profile reads inside `update_profile` | HTTP 429, HTTP 503, timeout and connection errors, up to 3 attempts |
| Custom workout archive download inside `list_custom_workouts`, `create_custom_workout` and `update_custom_workout` | HTTP 404: wait 0.5, 1, 2 and 4 seconds, read the list again and download the new archive, up to 5 attempts. If HTTP 404 remains, retry the read later |
| `download_fit` address request, FIT file download, catalog ZIP download and custom workout ZIP download | HTTP 429, HTTP 503, timeout and connection errors, up to 3 attempts |
| Profile update | An update is not repeated after a timeout, a dropped connection, HTTP 429 or a 5xx response. When the client was created with `username` and `password`, it is sent once more after a rejected token, because the server did not apply the first one. |
| `schedule_workout`, `delete_calendar_entry` | A write is not repeated after a timeout, a dropped connection, HTTP 429 or a 5xx response. When the client was created with `username` and `password`, it is sent once more after a rejected token, because the server did not apply the first one. After an unknown outcome, read the calendar before retrying. |
| `add_favorite_workout`, `remove_favorite_workout` | A write is not repeated after a timeout, a dropped connection, HTTP 429 or a 5xx response. When the client was created with `username` and `password`, the whole operation is sent once more after a rejected token, starting from the read. After an unknown outcome, call `list_favorite_workouts` before retrying. |
| `create_custom_workout`, `update_custom_workout`, `delete_custom_workout` | A write is not repeated after a timeout, a dropped connection, HTTP 429 or a 5xx response. When the client was created with `username` and `password`, the whole operation is sent once more after a rejected token. `create_custom_workout` reuses the same identifier. After an unknown outcome, call `list_custom_workouts` after a few seconds. A blind retry of `create_custom_workout` creates a second workout. |

The 60 second limit is the sum of waits across all attempts of one request, not the length of one wait. `Retry-After` is honoured when the sum still fits that limit.

Re-login after a rejected token is described in [sessions](sessions.md).
