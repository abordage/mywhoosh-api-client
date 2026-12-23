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

## Errors

A naive datetime, or `end` that is not after `start`, raises `ValueError`.

A rejected token raises `AuthenticationError`.
