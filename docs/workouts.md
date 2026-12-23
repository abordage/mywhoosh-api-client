# Workouts

## Favorites

`list_favorite_workouts` returns the favorite workouts of the logged-in account. The session must contain `whoosh_id`. Results keep the order sent by the server. An empty list is an empty tuple.

```python
for workout in client.list_favorite_workouts():
    print(workout.workout_id, workout.title)
```

| Field | Meaning |
| --- | --- |
| `FavoriteWorkout.workout_id` | workout identifier, string |
| `FavoriteWorkout.title` | text |

A missing or empty title is `None`. A missing identifier raises `ResponseError` that names the field and does not include the value.

The request address contains `whoosh_id`. The library log does not write that address. `httpx` at INFO writes request URLs, so leave `httpx` below INFO if the log must not contain `whoosh_id`.

## Catalog

`list_workouts` returns the ready-made workouts. The library does not cache the catalog. The download is about 1.5 MB. Keep the result if you need it more than once.

```python
favorites = {item.workout_id: item for item in client.list_favorite_workouts()}
for workout in client.list_workouts():
    if workout.workout_id in favorites:
        print(workout.workout_id, workout.title, workout.duration, workout.tss)
```

A favorite can be placed on a day with `schedule_workout`. `tss` is the catalog value. The app may write a slightly different TSS to the calendar. `schedule_workout` does not accept `tss=None`.

The second example places one workout on the calendar: the first favorite that has `tss`. Each run adds a new record.

```python
from datetime import UTC, datetime

start = datetime(2026, 12, 24, tzinfo=UTC)
favorites = {item.workout_id for item in client.list_favorite_workouts()}
for workout in client.list_workouts():
    if workout.workout_id not in favorites or workout.tss is None:
        continue
    client.schedule_workout(
        workout.workout_id,
        start,
        title=workout.title,
        duration=workout.duration,
        description=workout.description,
        tss=workout.tss,
    )
    break
```

| Field | Meaning |
| --- | --- |
| `Workout.workout_id` | workout identifier, string |
| `Workout.title` | text |
| `Workout.description` | text |
| `Workout.duration` | `timedelta` |
| `Workout.tss` | catalog training stress score, or `None` |
| `Workout.category` | category name |

A missing or empty description is `None`. A missing `tss` is `None`. Zero is kept.

The catalog ZIP address is not written to the library log. `httpx` at INFO writes request URLs.
