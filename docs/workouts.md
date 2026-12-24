# Workouts

## Favorites

`list_favorite_workouts` returns the favorite workouts of the logged-in account. The session must contain `whoosh_id`. Results keep the order sent by the server. An empty list is an empty tuple.

```python
for workout in client.list_favorite_workouts():
    print(workout.id, workout.title)
```

| Field | Meaning |
| --- | --- |
| `FavoriteWorkout.id` | workout identifier, string |
| `FavoriteWorkout.title` | text |

A missing or empty title is `None`. A missing identifier raises `ResponseError` that names the field and does not include the value.

The request address contains `whoosh_id`. The library log does not write that address. `httpx` at INFO writes request URLs, so leave `httpx` below INFO if the log must not contain `whoosh_id`.

`add_favorite_workout` adds one catalog workout to favorites. Pass the catalog `Workout`. An id is not enough: the server stores the title, and the client cannot take it from the id alone. `remove_favorite_workout` removes one workout. Pass a catalog `Workout`, a `FavoriteWorkout` or an id. Both return the list read back from the server. The workout id must be a decimal number without leading zeros and at most 19 digits.

The server stores the favorite list as a whole. A change made in the official app between the read and the write is lost. Close the app before calling these methods. If the write was sent and it is unknown whether the server applied it, or the confirming read failed or returned another list, the method raises `WriteOutcomeUnknownError`. Call the same method again with the same arguments.

```python
workout = next(item for item in client.list_workouts() if item.id == "42")
client.add_favorite_workout(workout)
client.remove_favorite_workout(workout)
```

If the workout is already a favorite, `add_favorite_workout` does not write. If it is already absent, `remove_favorite_workout` does not write. Removing the only favorite writes an empty list.

## Catalog

`list_workouts` returns the ready-made workouts. The library does not cache the catalog. The download is about 1.5 MB. Keep the result if you need it more than once.

```python
favorites = {item.id: item for item in client.list_favorite_workouts()}
for workout in client.list_workouts():
    if workout.id in favorites:
        print(workout.id, workout.title, workout.duration, workout.tss)
```

A favorite can be placed on a day with `schedule_workout`. Pass the catalog `Workout`. `tss=None` is sent as 0. The app may write a slightly different TSS to the calendar.

The second example places one workout on the calendar: the first favorite. Each run adds a new record.

```python
from datetime import UTC, datetime

start = datetime(2026, 12, 24, tzinfo=UTC)
favorites = {item.id for item in client.list_favorite_workouts()}
for workout in client.list_workouts():
    if workout.id not in favorites:
        continue
    client.schedule_workout(workout, start)
    break
```

| Field | Meaning |
| --- | --- |
| `Workout.id` | workout identifier, string |
| `Workout.title` | text |
| `Workout.description` | text |
| `Workout.duration` | `timedelta` |
| `Workout.tss` | catalog training stress score, or `None` |
| `Workout.category` | category name |
| `Workout.intensity_factor` | catalog intensity factor, or `None` |
| `Workout.steps` | workout steps |

A missing or empty description is `None`. A missing `tss` is `None`. Zero is kept.

The catalog ZIP address is not written to the library log. `httpx` at INFO writes request URLs.

## Steps

`list_workouts` and `list_custom_workouts` fill `steps`. Power values are fractions of FTP: `0.75` means 75 percent of FTP. Convert a fraction to watts with `get_profile`:

```python
profile = client.get_profile()
workout = client.list_workouts()[0]
if profile.ftp_watts is not None:
    for step in workout.steps:
        if step.power_start is not None:
            print(step.power_start * profile.ftp_watts)
```

| Field | Meaning |
| --- | --- |
| `WorkoutStep.step_type` | `warm_up`, `steady`, `cool_down`, `free_ride`, or `unknown` |
| `WorkoutStep.duration` | `timedelta` |
| `WorkoutStep.power_start` | FTP fraction at the start, or `None` |
| `WorkoutStep.power_end` | FTP fraction at the end, or `None` |
| `WorkoutStep.cadence_rpm` | cadence, or `None` when the value is missing or zero |
| `WorkoutStep.messages` | step messages |
| `WorkoutMessage.text` | text |
| `WorkoutMessage.offset` | `timedelta` from the start of the step |

A steady step uses one power for both ends. A warm-up or cool-down uses the start and end powers. A free ride has both powers as `None`. An unknown step type is `unknown` with both powers as `None`. An empty message is skipped. `offset` can be negative or longer than the step. The library returns that value as sent.

## Custom workouts

Pass a custom workout to `schedule_workout` to place it on a day. See [Calendar](calendar.md).

`list_custom_workouts` returns the custom workouts of the logged-in account. An empty list is an empty tuple.

```python
for workout in client.list_custom_workouts():
    print(workout.id, workout.title, workout.duration, workout.tss)
```

| Field | Meaning |
| --- | --- |
| `CustomWorkout.id` | workout identifier, string |
| `CustomWorkout.title` | text |
| `CustomWorkout.description` | text |
| `CustomWorkout.duration` | `timedelta` |
| `CustomWorkout.tss` | training stress score, or `None` |
| `CustomWorkout.intensity_factor` | intensity factor, or `None` |
| `CustomWorkout.steps` | workout steps |

A missing or empty description is `None`. A missing `tss` or intensity factor is `None`. Duration zero is kept: an unfinished custom workout does not hide the rest of the list.

## Create, update and delete custom workouts

`create_custom_workout` creates one custom workout. `update_custom_workout` changes the title, description or steps. `delete_custom_workout` deletes one workout. Both `update_custom_workout` and `delete_custom_workout` accept a `CustomWorkout` or an id. A catalog `Workout` is rejected. Power values are fractions of FTP: `0.9` means 90 percent of FTP, and `90` means 9000 percent. The library computes `IF` and `TSS`. A workout with only free-ride steps has `IF` 0 and `TSS` 0.

`create_custom_workout` and `update_custom_workout` return the workout in the form that was sent. They do not wait for the list. If the workout is not in the current list, `update_custom_workout` raises `WorkoutNotFoundError` and does not send the write. `delete_custom_workout` does not read the list before the write. A missing workout is not an error. If the workout is used in a plan, the server can answer HTTP 200 with `"error": true` and leave the workout in place. The method then raises `RequestRefusedError` and does not read the list. After an accepted delete the method reads the list. If the workout is gone, the call succeeds. If it is still present, the method waits 0.5, 1, 2 and 4 seconds and reads the list after each wait. If the workout is still present, or a confirming read fails, the method raises `WriteOutcomeUnknownError`. The library does not send the delete again.

`None` leaves a field unchanged. `description=""` clears the description. New steps replace the old steps as a whole. Settings of the old steps that the library does not expose are reset.

| Step type | Power |
| --- | --- |
| `WARM_UP`, `COOL_DOWN` | both `power_start` and `power_end` |
| `STEADY` | both powers, and they must be equal |
| `FREE_RIDE` | both powers `None` |
| `UNKNOWN` | not accepted |

`duration` is whole seconds greater than zero. A message offset is whole seconds from zero to the step duration.

### Create

Build steps with `WorkoutStep.warm_up`, `WorkoutStep.steady`, `WorkoutStep.cool_down` and `WorkoutStep.free_ride`. `steady` takes one `power` value. To repeat an interval, multiply a list of steps. Power and duration limits are checked by `create_custom_workout`, before the request.

```python
from datetime import timedelta

from mywhoosh_api_client import WorkoutMessage, WorkoutStep

interval = [
    WorkoutStep.steady(timedelta(minutes=4), power=1.05, cadence_rpm=95),
    WorkoutStep.steady(timedelta(minutes=2), power=0.55),
]
created = client.create_custom_workout(
    title="VO2max 5x4",
    description="Five intervals of four minutes",
    steps=[
        WorkoutStep.warm_up(
            timedelta(minutes=10),
            power_start=0.5,
            power_end=0.75,
            messages=[
                WorkoutMessage(text="Spin easily", offset=timedelta(seconds=10)),
            ],
        ),
        *interval * 5,
        WorkoutStep.free_ride(timedelta(minutes=5)),
        WorkoutStep.cool_down(timedelta(minutes=5), power_start=0.6, power_end=0.4),
    ],
)
```

`get_free_workout_slots` returns the number of free custom workout slots. Each new custom workout occupies one slot. Changing a workout does not occupy a slot. Deleting a workout frees a slot. A negative value is returned as sent. Check the number before `create_custom_workout`:

```python
from datetime import timedelta

from mywhoosh_api_client import WorkoutStep

if client.get_free_workout_slots() > 0:
    created = client.create_custom_workout(
        title="VO2max 5x4",
        steps=[WorkoutStep.steady(timedelta(minutes=20), power=0.75)],
    )
```

### Update

Take the steps from `list_custom_workouts`, replace one with `model_copy`, and send the whole set.

```python
workout = next(item for item in client.list_custom_workouts() if item.title == "VO2max 5x4")
steps = list(workout.steps)
steps[1] = steps[1].model_copy(update={"power_start": 1.1, "power_end": 1.1})
client.update_custom_workout(workout, steps=steps)
client.update_custom_workout(workout, title="VO2max 5x4 hard")
```

### Delete

```python
client.delete_custom_workout(workout)
```

The server can accept a delete and not apply it, for example when another delete was sent just before. `delete_custom_workout` returns only after the workout is gone from the list, so workouts can be deleted one after another. If the method raises `WriteOutcomeUnknownError`, call it again with the same id.

If the write was sent and it is unknown whether the server applied it, the method raises `WriteOutcomeUnknownError`. After `create_custom_workout`, call `list_custom_workouts`. A blind retry of `create_custom_workout` creates a second workout. `update_custom_workout` and `delete_custom_workout` can be called again with the same arguments.
