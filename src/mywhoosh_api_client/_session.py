"""Session storage. The caller chooses the path. The library does not look up secrets."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from mywhoosh_api_client._errors import SessionStoreError
from mywhoosh_api_client._private_fs import GROUP_OR_OTHER, POSIX, write_owner_only_file

if TYPE_CHECKING:
    from pathlib import Path

_FORMAT_VERSION = 1


@dataclass(frozen=True, slots=True)
class Session:
    """Device id and optional access token, Whoosh id and refresh token.

    All fields are omitted from ``repr``. ``download_fit`` and the profile,
    achievement and favorite workout methods need ``whoosh_id``. A custom store
    must save that field, or a later call cannot start. ``refresh_session`` needs ``refresh_token``.
    """

    device_id: str
    access_token: str | None = None
    whoosh_id: str | None = None
    refresh_token: str | None = None

    def __repr__(self) -> str:
        return "Session()"


class SessionStore(Protocol):
    """Load and save the session of one account.

    ``download_fit`` and the profile, achievement and favorite workout methods
    need ``whoosh_id``. A store that drops that field forces a new login, and
    these methods still fail until the store keeps ``whoosh_id``. A store that drops
    ``refresh_token`` works, but ``refresh_session`` cannot be used.
    """

    def load(self) -> Session | None:
        """Return the stored session, or None if none is stored."""

    def save(self, session: Session) -> None:
        """Replace the stored session."""

    def clear(self) -> None:
        """Remove the stored session if it exists."""


class MemorySessionStore:
    """Keep one session in memory. Used when the caller does not pass a store."""

    def __init__(self) -> None:
        self._session: Session | None = None

    def __repr__(self) -> str:
        return "MemorySessionStore()"

    def load(self) -> Session | None:
        """Return the stored session, or None if none is stored."""
        return self._session

    def save(self, session: Session) -> None:
        """Replace the stored session."""
        _validate_session(session)
        self._session = session

    def clear(self) -> None:
        """Remove the stored session if it exists."""
        self._session = None


class FileSessionStore:
    """Store one session in a file. On POSIX the file is owner-only."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def __repr__(self) -> str:
        return f"FileSessionStore({str(self._path)!r})"

    def load(self) -> Session | None:
        """Return the stored session, or None if none is stored."""
        invalid_encoding = False
        raw = ""
        try:
            if not self._path.exists():
                return None
            if POSIX:
                mode = self._path.stat().st_mode
                if mode & GROUP_OR_OTHER:
                    raise SessionStoreError("session file permissions are wider than 0600")
            raw = self._path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            invalid_encoding = True
        except OSError as exc:
            raise SessionStoreError("session file could not be read") from exc
        if invalid_encoding:
            raise SessionStoreError("session file is not valid JSON")
        return _session_from_json(raw)

    def save(self, session: Session) -> None:
        """Replace the stored session."""
        _validate_session(session)
        payload = {
            "version": _FORMAT_VERSION,
            "device_id": session.device_id,
            "access_token": session.access_token,
            "whoosh_id": session.whoosh_id,
            "refresh_token": session.refresh_token,
        }
        encoded = json.dumps(payload, separators=(",", ":")) + "\n"
        try:
            write_owner_only_file(self._path, encoded.encode())
        except OSError as exc:
            raise SessionStoreError("session file could not be written") from exc

    def clear(self) -> None:
        """Remove the stored session if it exists."""
        try:
            self._path.unlink()
        except FileNotFoundError:
            return


def _validate_session(session: Session) -> None:
    if not _single_line(session.device_id):
        raise SessionStoreError("device id must be a single non-empty line")
    token = session.access_token
    if token is not None and not _single_line(token):
        raise SessionStoreError("token must be a single non-empty line")
    whoosh_id = session.whoosh_id
    if whoosh_id is not None and not _single_line(whoosh_id):
        raise SessionStoreError("whoosh id must be a single non-empty line")
    refresh_token = session.refresh_token
    if refresh_token is not None and not _single_line(refresh_token):
        raise SessionStoreError("refresh token must be a single non-empty line")


def _single_line(value: str) -> bool:
    return bool(value) and "\n" not in value and value.strip() == value


def _session_from_json(raw: str) -> Session:
    payload: object | None = None
    invalid = False
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        invalid = True
    if invalid:
        raise SessionStoreError("session file is not valid JSON")
    if not isinstance(payload, dict):
        raise SessionStoreError("session file is not a session object")
    if payload.get("version") != _FORMAT_VERSION:
        raise SessionStoreError("session file version is not supported")
    device_id = payload.get("device_id")
    access_token = payload.get("access_token")
    whoosh_id = payload.get("whoosh_id")
    refresh_token = payload.get("refresh_token")
    if not isinstance(device_id, str):
        raise SessionStoreError("session file is missing a device id")
    if access_token is not None and not isinstance(access_token, str):
        raise SessionStoreError("session file token is not a string")
    if whoosh_id is not None and not isinstance(whoosh_id, str):
        raise SessionStoreError("session file whoosh id is not a string")
    if refresh_token is not None and not isinstance(refresh_token, str):
        raise SessionStoreError("session file refresh token is not a string")
    session = Session(
        device_id=device_id,
        access_token=access_token,
        whoosh_id=whoosh_id,
        refresh_token=refresh_token,
    )
    _validate_session(session)
    return session
