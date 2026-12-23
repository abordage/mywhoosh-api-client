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
