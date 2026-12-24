"""Optional response cache. The caller chooses the folder."""

from __future__ import annotations

import hashlib
import re
import time
from typing import TYPE_CHECKING, Protocol

from mywhoosh_api_client._private_fs import GROUP_OR_OTHER, POSIX, write_owner_only_file

if TYPE_CHECKING:
    from datetime import timedelta
    from pathlib import Path

_CACHE_NAME = re.compile(r"^[0-9a-f]{64}$")
_TEMP_NAME = re.compile(r"^\.[0-9a-f]{64}\.")


class Cache(Protocol):
    """Load and save original server bytes for one cache key.

    ``max_age`` is ``None`` when the entry does not expire. A missing or
    expired entry is ``None``. The client treats a damaged entry as a miss.
    A storage failure is reported as ``OSError``. Other exceptions leave the
    client method.
    """

    def load(self, key: str, *, max_age: timedelta | None) -> bytes | None:
        """Return stored bytes, or None if the entry is missing or expired."""

    def save(self, key: str, content: bytes) -> None:
        """Replace the stored bytes for ``key``."""


class FileCache:
    """Store cache entries in a folder. On POSIX files are owner-only."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def __repr__(self) -> str:
        return f"FileCache({str(self._path)!r})"

    def load(self, key: str, *, max_age: timedelta | None) -> bytes | None:
        """Return stored bytes, or None if the entry is missing or expired."""
        path = self._entry_path(key)
        if not path.exists():
            return None
        if POSIX:
            mode = path.stat().st_mode
            if mode & GROUP_OR_OTHER:
                return None
        if max_age is not None:
            age = time.time() - path.stat().st_mtime
            if age < 0 or age > max_age.total_seconds():
                return None
        return path.read_bytes()

    def save(self, key: str, content: bytes) -> None:
        """Replace the stored bytes for ``key``."""
        write_owner_only_file(self._entry_path(key), content)

    def clear(self) -> None:
        """Remove files this cache created. Other files in the folder stay."""
        if not self._path.is_dir():
            return
        for child in self._path.iterdir():
            if not child.is_file():
                continue
            name = child.name
            if _CACHE_NAME.fullmatch(name) is not None or _TEMP_NAME.match(name) is not None:
                child.unlink()

    def _entry_path(self, key: str) -> Path:
        return self._path / cache_filename(key)


def cache_filename(key: str) -> str:
    """Return the SHA-256 hex name for ``key``."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def fit_cache_key(activity_file_id: str) -> str:
    """Return the cache key for one FIT file."""
    return f"fit:{activity_file_id}"


def summary_cache_key(activity_file_id: str) -> str:
    """Return the cache key for one activity summary."""
    return f"summary:{activity_file_id}"


WORKOUTS_CACHE_KEY = "workouts"
ROUTES_CACHE_KEY = "routes"
ACHIEVEMENTS_CACHE_KEY = "achievements-catalog"
