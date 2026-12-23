"""Parse the ready-made workout catalog."""

from __future__ import annotations

import io
import re
import zipfile
import zlib
from datetime import timedelta

from mywhoosh_api_client._errors import ResponseError
from mywhoosh_api_client._models import Workout
from mywhoosh_api_client._payload import (
    checked_envelope,
    json_object,
    optional_text,
    optional_tss,
)

LIBRARY_PATH = "/http-service/v1/game/game-title-data"
MAX_ZIP_FILES = 5000
MAX_ZIP_MEMBER_BYTES = 1 * 1024 * 1024
MAX_ZIP_UNCOMPRESSED_BYTES = 64 * 1024 * 1024
_CATEGORY_PREFIX = "Workouts/Categories/"
_CATEGORY_SUFFIX = re.compile(r"^(.*)_Category_[0-9]+$")
_ARCHIVE_ERRORS = (
    zipfile.BadZipFile,
    zlib.error,
    EOFError,
    NotImplementedError,
    RuntimeError,
    ValueError,
    OSError,
)


def parse_library_zip_url(content: bytes) -> str:
    """Return the catalog ZIP URL. Other response keys are ignored."""
    payload = json_object(content, "library")
    url = _zip_url(payload)
    if url is None:
        data = payload.get("data")
        if isinstance(data, dict):
            url = _zip_url(data)
    if url is None:
        checked_envelope(payload, "library")
        raise ResponseError("library response is incomplete: MyWhooshWorkoutsZipURL")
    return url


def parse_workout_catalog(payload: bytes) -> tuple[Workout, ...]:
    """Return catalog workouts from a ZIP archive."""
    workouts: list[Workout] = []
    seen: set[str] = set()
    total = 0
    try:
        archive = zipfile.ZipFile(io.BytesIO(payload))
    except zipfile.BadZipFile:
        raise ResponseError("library archive is not a ZIP file") from None
    except _ARCHIVE_ERRORS:
        raise ResponseError("library archive could not be read") from None
    try:
        with archive:
            infos = archive.infolist()
            if len(infos) > MAX_ZIP_FILES:
                raise ResponseError("library archive has too many files")
            for info in infos:
                category = _category_name(info.filename)
                if category is None:
                    continue
                raw = _read_member(archive, info, total)
                total += len(raw)
                workout = _parse_workout(raw, category, len(workouts))
                if workout.workout_id in seen:
                    raise ResponseError("library archive has a duplicate workout id")
                seen.add(workout.workout_id)
                workouts.append(workout)
    except ResponseError:
        raise
    except _ARCHIVE_ERRORS:
        raise ResponseError("library archive could not be read") from None
    if not workouts:
        raise ResponseError("library archive has no workouts")
    return tuple(workouts)


def _zip_url(payload: dict[str, object]) -> str | None:
    value = payload.get("MyWhooshWorkoutsZipURL")
    if isinstance(value, str) and value != "":
        return value
    return None


def _category_name(filename: str) -> str | None:
    if filename.endswith("/") or not filename.lower().endswith(".json"):
        return None
    if not filename.startswith(_CATEGORY_PREFIX):
        return None
    rest = filename[len(_CATEGORY_PREFIX) :]
    parts = rest.split("/")
    if len(parts) != 2 or parts[0] == "" or parts[1] == "":
        return None
    matched = _CATEGORY_SUFFIX.fullmatch(parts[0])
    if matched is None:
        return parts[0]
    if matched.group(1) == "":
        raise ResponseError("library archive has an invalid category path")
    return matched.group(1)


def _read_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo, total: int) -> bytes:
    chunks: list[bytes] = []
    size = 0
    try:
        with archive.open(info) as handle:
            while True:
                chunk = handle.read(64 * 1024)
                if chunk == b"":
                    break
                size += len(chunk)
                if size > MAX_ZIP_MEMBER_BYTES:
                    raise ResponseError("library archive member is too large")
                if total + size > MAX_ZIP_UNCOMPRESSED_BYTES:
                    raise ResponseError("library archive contents are too large")
                chunks.append(chunk)
    except ResponseError:
        raise
    except _ARCHIVE_ERRORS:
        raise ResponseError("library archive could not be read") from None
    return b"".join(chunks)


def _parse_workout(raw: bytes, category: str, index: int) -> Workout:
    prefix = f"workouts.{index}"
    item = {str(key).casefold(): value for key, value in json_object(raw, prefix).items()}
    workout_id = _workout_id(item.get("id"), f"{prefix}.workout_id")
    title = optional_text(item.get("name"), f"{prefix}.title", "library")
    if title is None or title.strip() == "":
        raise ResponseError(f"library response is incomplete: {prefix}.title")
    description = optional_text(item.get("description"), f"{prefix}.description", "library")
    seconds = _time_seconds(item.get("time"), f"{prefix}.duration")
    tss = optional_tss(item.get("tss"), f"{prefix}.tss", "library")
    try:
        duration = timedelta(seconds=seconds)
    except OverflowError:
        raise ResponseError(f"library response is incomplete: {prefix}.duration") from None
    return Workout(
        workout_id=workout_id,
        title=title,
        description=description,
        duration=duration,
        tss=tss,
        category=category,
    )


def _workout_id(value: object, field: str) -> str:
    if isinstance(value, bool) or value is None:
        raise ResponseError(f"library response is incomplete: {field}")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and value != "" and value.strip() == value:
        return value
    raise ResponseError(f"library response is incomplete: {field}")


def _time_seconds(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ResponseError(f"library response is incomplete: {field}")
    return value
