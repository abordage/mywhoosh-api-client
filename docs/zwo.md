# ZWO files

`parse_zwo` reads a ZWO file. `format_zwo` writes one. The functions do not use the network and do not open files. Read and write the bytes in the caller.

`parse_zwo` returns a `ZwoWorkout`. The result passes the same checks as `create_custom_workout`. Check free slots before creating a custom workout from a file:

```python
from pathlib import Path

from mywhoosh_api_client import parse_zwo

parsed = parse_zwo(Path("workout.zwo").read_bytes())
if client.get_free_workout_slots() > 0:
    created = client.create_custom_workout(
        title=parsed.title,
        description=parsed.description,
        steps=parsed.steps,
    )
```

Write one custom workout to a file:

```python
from pathlib import Path

from mywhoosh_api_client import format_zwo

workout = client.list_custom_workouts()[0]
Path("workout.zwo").write_bytes(format_zwo(workout))
```

`format_zwo` accepts a catalog `Workout`, a `CustomWorkout` or a `ZwoWorkout`.

| Field | Meaning |
| --- | --- |
| `ZwoWorkout.title` | text |
| `ZwoWorkout.description` | text, or `None` |
| `ZwoWorkout.steps` | workout steps |
| `ZwoWorkout.duration` | `timedelta`, computed from `steps` |
| `ZwoWorkout.tss` | training stress score, computed from `steps` |
| `ZwoWorkout.intensity_factor` | intensity factor, computed from `steps` |

`duration` is the sum of the current step durations. `tss` and `intensity_factor` use the same calculation as `create_custom_workout`. These three values are computed from the current `steps`, so `model_copy(update={"steps": ...})` does not leave the old values.

They do not appear in `model_dump()`. `tss` and `intensity_factor` raise `ValueError` if the step power is too large. `repr` shows only the number of steps. Title, description and message texts are omitted.

## Supported elements

Element and attribute names ignore case. `sportType` and `durationType` ignore case and surrounding spaces. An empty `description`, `sportType` or `durationType` is treated as missing. An empty number is rejected.

| In the file | Result |
| --- | --- |
| `SteadyState` with `Power` | `STEADY` |
| `SteadyState` with equal `PowerLow` and `PowerHigh` | `STEADY` |
| `Warmup`, `Ramp`, `Cooldown` | `PowerLow` is the start, `PowerHigh` is the end. Rising power is `WARM_UP`, falling power is `COOL_DOWN`, equal power is `STEADY` |
| `IntervalsT` | `Repeat` pairs of `STEADY` steps |
| `FreeRide` | `FREE_RIDE` |

Duration is rounded to a whole second. Power is rounded to 4 decimal places. Cadence `0` or a missing cadence is `None`. A missing description, an empty description, or a description made only of spaces and line breaks is `None`. A description that contains text is kept as sent. `textevent` uses `timeoffset` in seconds from the start of the element. In `IntervalsT` the offset is from the start of the whole block and is moved to the matching repeated step.

`format_zwo` writes `SteadyState` and `FreeRide`. It does not fold repeated steps into `IntervalsT`. The first step with rising power is `Warmup`, the last step with falling power is `Cooldown`, and any other ramp is `Ramp`. Equal power is `SteadyState`. `PowerLow` is always the start. A message offset is rounded to a whole second.

`parse_zwo(format_zwo(workout))` keeps the title, description, step count, durations, powers to 4 decimal places, cadence and messages. A ramp type can change when it did not match the power direction. An empty description and `None` are the same. `\r\n` and `\r` in the title, description and messages are written as `\n`. A message offset is rounded to a whole second.

Some catalog workouts have messages outside the step. `format_zwo` rejects those messages. Drop only them, then write the workout:

```python
from datetime import timedelta

steps = tuple(
    step.model_copy(
        update={
            "messages": tuple(
                message
                for message in step.messages
                if timedelta(0) <= message.offset <= step.duration
            )
        }
    )
    for step in workout.steps
)
data = format_zwo(workout.model_copy(update={"steps": steps}))
```

## Errors

`parse_zwo` and `format_zwo` raise `ValueError`. The message names the element number inside `<workout>` when the error belongs to one element. Title, description and message texts are not included.

Reading rejects a document type declaration, a namespace, broken XML, a root other than `workout_file`, a missing, empty or repeated `name`, a missing, empty or repeated `workout`, a repeated `description`, `sportType` or `durationType`, a `sportType` other than `bike` or `ride`, a `durationType` other than `time`, `MaxEffort`, `RestDay`, `SolidState`, any other unknown element inside `<workout>`, `SteadyState` with different `PowerLow` and `PowerHigh` and no `Power`, `IntervalsT` without `OnPower` or `OffPower` or with a power range such as `PowerOnLow`, a `textevent` directly inside `<workout>`, a missing `timeoffset`, an offset outside the element, a `Repeat` that is not an integer greater than zero, more than 1000 steps after repeats are expanded, and a workout longer than 24 hours.

Writing rejects `UNKNOWN`, an empty step list, a duration that is not whole seconds greater than zero, a message outside the step, a character that XML 1.0 does not allow, more than 1000 steps, and a workout longer than 24 hours.

## Not transferred

`TextNotification`, `gameplayevent`, `pace`, `FlatRoad`, `CadenceLow`, `CadenceHigh`, other unknown attributes and other top-level fields are skipped. A cadence range cannot be stored on `WorkoutStep`. `\r\n` and `\r` are written as `\n`.
