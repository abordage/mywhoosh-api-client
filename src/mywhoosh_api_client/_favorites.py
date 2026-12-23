"""Parse and encode the favorite workout list."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from mywhoosh_api_client._errors import ResponseError
from mywhoosh_api_client._models import FavoriteWorkout
from mywhoosh_api_client._payload import checked_envelope, json_object, optional_text

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

FAVORITE_PATH = "/mobile/workout/download"
FAVORITE_UPLOAD_PATH = "/mobile/workout/upload"
FAVORITE_TYPE = "favorite"
FAVORITE_ITEM_TYPE = "E_Cycling"
FAVORITE_FILE_NAME = "favorites.json"


def parse_favorites(content: bytes) -> tuple[FavoriteWorkout, ...]:
    """Return favorite workouts in server order."""
    return favorites_from_items(parse_favorite_items(content))


def favorites_from_items(items: Sequence[Mapping[str, object]]) -> tuple[FavoriteWorkout, ...]:
    """Return public favorite models from items that already passed the shared check."""
    return tuple(_parse_item(item, index) for index, item in enumerate(items))


def parse_favorite_items(content: bytes) -> tuple[dict[str, object], ...]:
    """Return favorite items after the shared item check, keeping original fields."""
    payload = checked_envelope(json_object(content, "favorite"), "favorite")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ResponseError("favorite response is incomplete: data:dict_type")
    items = data.get("listOfFavouriteWorkouts")
    if not isinstance(items, list):
        raise ResponseError(
            "favorite response is incomplete: data.listOfFavouriteWorkouts:list_type"
        )
    parsed: list[dict[str, object]] = []
    for index, item in enumerate(items):
        _parse_item(item, index)
        if not isinstance(item, dict):
            raise ResponseError(
                f"favorite response is incomplete: data.listOfFavouriteWorkouts.{index}:dict_type"
            )
        parsed.append(dict(item))
    return tuple(parsed)


def parse_favorite_write(content: bytes) -> None:
    """Reject a failed favorite write envelope."""
    checked_envelope(json_object(content, "favorite"), "favorite")


def favorite_upload_bytes(items: Sequence[Mapping[str, object]]) -> bytes:
    """Encode the favorite list for the upload file part."""
    body = {"listOfFavouriteWorkouts": [dict(item) for item in items]}
    return json.dumps(body, ensure_ascii=True, separators=(",", ":")).encode("utf-8")


def favorite_item_id(item: Mapping[str, object]) -> str:
    """Return the workout identifier of a checked favorite item as a string."""
    return _workout_id(item.get("workoutId"), "workout_id")


def new_favorite_item(workout_id: str, title: str) -> dict[str, object]:
    """Return a new favorite item with a numeric workout id."""
    return {
        "workoutName": title,
        "workoutId": int(workout_id),
        "type": FAVORITE_ITEM_TYPE,
    }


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
