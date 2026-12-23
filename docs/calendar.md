# Calendar

## List

`list_calendar` returns calendar entries whose start is in `[start, end)`. `start` is included and `end` is excluded. Both values must be datetimes with a timezone. Fractional seconds are rounded up.

The server selects entries by start time. An entry that began before `start` is omitted even if it is still in progress.

Results are sorted by `starts_at`, then by `id`.

```python
from datetime import UTC, datetime, timedelta

start = datetime(2026, 12, 1, tzinfo=UTC)
end = start + timedelta(days=7)
for entry in client.list_calendar(start, end):
    print(entry.starts_at, entry.title, entry.state)
```

An empty period returns an empty tuple.

The app plans a workout for a day and sets the time itself. Do not treat the time of a planned entry as a scheduled start.

## Fields

| Field | Meaning |
| --- | --- |
| `CalendarEntry.id` | identifier |
| `CalendarEntry.type` | `workout`, `event`, `free_ride` or `unknown` |
| `CalendarEntry.state` | `not_started`, `completed` or `unknown` |
| `CalendarEntry.workout_id` | workout identifier, only for `workout` |
| `CalendarEntry.title` | text |
| `CalendarEntry.description` | text |
| `CalendarEntry.starts_at` | datetime, UTC |
| `CalendarEntry.ends_at` | datetime, UTC |
| `CalendarEntry.tss` | training stress score |
| `CalendarEntry.sport_type` | text |

A missing or empty text field is `None`. `tss` keeps zero. `ends_at` is `None` when the server has no end. An unknown type or state is `unknown`. An invalid field raises `ResponseError` that names the field and does not include the value.

The identifier, workout id, title, description, times and `tss` are omitted from `repr`.

## Schedule

`schedule_workout` places one workout on the calendar and returns the entry parsed from the create response. `workout_id` comes from `CalendarEntry.workout_id` of an existing workout entry. If that value is `None`, the entry cannot be scheduled again.

`title` and `duration` are required. `start` must be a datetime with a timezone. Fractional seconds of `start` and `duration` are rounded up. The app plans workouts by day. `start` selects the day, and its time is stored as sent.

The example copies one existing workout to the same weekday one week later.

```python
from datetime import UTC, datetime, timedelta

start = datetime(2026, 12, 1, tzinfo=UTC)
end = start + timedelta(days=7)
for entry in client.list_calendar(start, end):
    if entry.workout_id is None or entry.title is None or entry.ends_at is None:
        continue
    client.schedule_workout(
        entry.workout_id,
        entry.starts_at + timedelta(days=7),
        title=entry.title,
        duration=entry.ends_at - entry.starts_at,
        description=entry.description,
        tss=0 if entry.tss is None else entry.tss,
    )
    break
```

The write is not repeated after a timeout, a dropped connection, HTTP 429 or a 5xx response. After an unknown outcome, read the calendar before calling `schedule_workout` again.

## Delete

`delete_calendar_entry` deletes one entry by id. It does not check the entry state. It deletes a completed entry if the server allows it.

A missing entry raises `APIError` with `status_code` 404. After an unknown outcome, HTTP 404 on a later delete means the entry is already gone.

The write is not repeated after a timeout, a dropped connection, HTTP 429 or a 5xx response.

`httpx` writes the request address at INFO, including the entry id in a delete path. See [Activities and FIT](activities.md) for the logger setting.

## Errors

An invalid argument raises `ValueError`. For `list_calendar`, that includes a naive datetime and `end` that is not after `start`.

A rejected token raises `AuthenticationError`.
