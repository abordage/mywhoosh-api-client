"""Parse the favorite workout list."""

from __future__ import annotations

from mywhoosh_api_client._errors import ResponseError
from mywhoosh_api_client._models import FavoriteWorkout
from mywhoosh_api_client._payload import checked_envelope, json_object, optional_text

FAVORITE_PATH = "/mobile/workout/download"
FAVORITE_TYPE = "favorite"


def parse_favorites(content: bytes) -> tuple[FavoriteWorkout, ...]:
    """Return favorite workouts in server order."""
    payload = checked_envelope(json_object(content, "favorite"), "favorite")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ResponseError("favorite response is incomplete: data:dict_type")
    items = data.get("listOfFavouriteWorkouts")
    if not isinstance(items, list):
        raise ResponseError(
            "favorite response is incomplete: data.listOfFavouriteWorkouts:list_type"
        )
    return tuple(_parse_item(item, index) for index, item in enumerate(items))


def _parse_item(item: object, index: int) -> FavoriteWorkout:
    prefix = f"data.listOfFavouriteWorkouts.{index}"
    if not isinstance(item, dict):
        raise ResponseError(f"favorite response is incomplete: {prefix}:dict_type")
    workout_id = _workout_id(item.get("workoutId"), f"{prefix}.workout_id")
    title = optional_text(item.get("workoutName"), f"{prefix}.title", "favorite")
    return FavoriteWorkout(workout_id=workout_id, title=title)


def _workout_id(value: object, field: str) -> str:
    if isinstance(value, bool) or value is None or value == "":
        raise ResponseError(f"favorite response is incomplete: {field}")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        if value.strip() == "":
            raise ResponseError(f"favorite response is incomplete: {field}")
        return value
    raise ResponseError(f"favorite response is incomplete: {field}")
