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
| `CalendarEntry.sport_type` | `cycling` or `unknown` |

A missing or empty text field is `None`. `tss` keeps zero. `ends_at` is `None` when the server has no end. An unknown type, state or sport is `unknown`. An invalid field raises `ResponseError` that names the field and does not include the value.

Only `id` is shown in `repr`.

## Schedule

`schedule_workout` places one workout on the calendar and returns the entry parsed from the create response. The first argument is a `Workout`, a `CustomWorkout` or a calendar `workout` entry. Title, description, duration and TSS come from that object. `tss=None` is sent as 0.

`start` must be a datetime with a timezone. Fractional seconds of `start` and duration are rounded up. Duration must be greater than zero. The app plans workouts by day. `start` selects the day, and its time is stored as sent.

A calendar entry needs `type` `workout`, `workout_id`, `title` and `ends_at`. `sport_type` must be `None` or `cycling`.

The first example places one catalog workout on a day. The title selects the workout.

```python
from datetime import UTC, datetime

start = datetime(2026, 12, 24, tzinfo=UTC)
for workout in client.list_workouts():
    if workout.title != "Endurance":
        continue
    client.schedule_workout(workout, start)
    break
```

The second example copies one existing workout to the same weekday one week later.

```python
from datetime import UTC, datetime, timedelta

from mywhoosh_api_client import CalendarEntryType

start = datetime(2026, 12, 1, tzinfo=UTC)
end = start + timedelta(days=7)
for entry in client.list_calendar(start, end):
    if entry.type is not CalendarEntryType.WORKOUT:
        continue
    client.schedule_workout(entry, entry.starts_at + timedelta(days=7))
    break
```

The write is not repeated after a timeout, a dropped connection, HTTP 429 or a 5xx response. If the write was sent and it is unknown whether the server applied it, the method raises `WriteOutcomeUnknownError`. Read the calendar before calling `schedule_workout` again.

```python
from datetime import UTC, datetime

from mywhoosh_api_client import WriteOutcomeUnknownError

start = datetime(2026, 12, 24, tzinfo=UTC)
end = datetime(2026, 12, 25, tzinfo=UTC)
workout = next(item for item in client.list_workouts() if item.title == "Endurance")
try:
    client.schedule_workout(workout, start)
except WriteOutcomeUnknownError:
    for entry in client.list_calendar(start, end):
        print(entry.id, entry.title)
```

## Delete

`delete_calendar_entry` deletes one entry by id. It does not check the entry state. It deletes a completed entry if the server allows it.

Deleting an entry that is already gone is not an error. After `WriteOutcomeUnknownError`, call `delete_calendar_entry` again with the same id.

HTTP 404 that does not report a missing entry raises `APIError`.

The write is not repeated after a timeout, a dropped connection, HTTP 429 or a 5xx response. If the write was sent and it is unknown whether the server applied it, the method raises `WriteOutcomeUnknownError`.

`httpx` writes the request address at INFO, including the entry id in a delete path. See [Activities and FIT](activities.md) for the logger setting.

## Errors

An invalid argument raises `ValueError`. For `list_calendar`, that includes a naive datetime and `end` that is not after `start`.

A rejected token raises `AuthenticationError`.
