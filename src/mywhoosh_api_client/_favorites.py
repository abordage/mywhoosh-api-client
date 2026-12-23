"""Parse the favorite workout list."""

from __future__ import annotations

from mywhoosh_api_client._errors import AuthenticationError, ResponseError, TokenRejectedError
from mywhoosh_api_client._models import FavoriteWorkout
from mywhoosh_api_client._payload import json_object

FAVORITE_PATH = "/mobile/workout/download"
FAVORITE_TYPE = "favorite"


def parse_favorites(content: bytes) -> tuple[FavoriteWorkout, ...]:
    """Return favorite workouts in server order."""
    payload = json_object(content, "favorite")
    if payload.get("status") is False:
        raise ResponseError("favorite response failed")
    code = payload.get("code")
    if code == 401:
        raise TokenRejectedError(AuthenticationError("token was rejected")) from None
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
    title = _optional_text(item.get("workoutName"), f"{prefix}.title")
    return FavoriteWorkout(workout_id=workout_id, title=title)


def _workout_id(value: object, field: str) -> str:
    if isinstance(value, bool) or value is None or value == "":
        raise ResponseError(f"favorite response is incomplete: {field}")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return value
    raise ResponseError(f"favorite response is incomplete: {field}")


def _optional_text(value: object, field: str) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ResponseError(f"favorite response is incomplete: {field}")
    return value
