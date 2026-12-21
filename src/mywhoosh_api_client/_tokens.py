"""Token storage. The caller chooses the path. The library does not look up secrets."""

from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path
from typing import Protocol

from mywhoosh_api_client._errors import TokenStoreError

_OWNER_ONLY_FILE = 0o600
_OWNER_ONLY_DIR = 0o700
_GROUP_OR_OTHER = stat.S_IRWXG | stat.S_IRWXO
_POSIX = os.name != "nt"


class TokenStore(Protocol):
    """Load, save and clear one account token."""

    def load(self) -> str | None:
        """Return the stored token, or None if none is stored."""

    def save(self, token: str) -> None:
        """Replace the stored token."""

    def clear(self) -> None:
        """Remove the stored token if it exists."""


class MemoryTokenStore:
    """Keep one token in memory. Used when the caller does not pass a store."""

    def __init__(self) -> None:
        self._token: str | None = None

    def __repr__(self) -> str:
        return "MemoryTokenStore()"

    def load(self) -> str | None:
        """Return the stored token, or None if none is stored."""
        return self._token

    def save(self, token: str) -> None:
        """Replace the stored token."""
        self._token = token

    def clear(self) -> None:
        """Remove the stored token if it exists."""
        self._token = None


class FileTokenStore:
    """Store one token in a file. On POSIX the file is owner-only."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def __repr__(self) -> str:
        return f"FileTokenStore({str(self._path)!r})"

    def load(self) -> str | None:
        """Return the stored token, or None if none is stored."""
        if not self._path.exists():
            return None
        if _POSIX:
            mode = self._path.stat().st_mode
            if mode & _GROUP_OR_OTHER:
                raise TokenStoreError("token file permissions are wider than 0600")
        token = self._path.read_text(encoding="utf-8")
        if token.endswith("\n"):
            token = token[:-1]
        if not token or "\n" in token or token.strip() != token:
            raise TokenStoreError("token file does not contain a single token")
        return token

    def save(self, token: str) -> None:
        """Replace the stored token."""
        if not token or "\n" in token or token.strip() != token:
            raise TokenStoreError("token must be a single non-empty line")
        parent = self._path.parent
        created_parent = not parent.exists()
        parent.mkdir(mode=_OWNER_ONLY_DIR, parents=True, exist_ok=True)
        if created_parent and _POSIX:
            parent.chmod(_OWNER_ONLY_DIR)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{self._path.name}.", dir=parent)
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(f"{token}\n".encode())
                handle.flush()
                os.fsync(handle.fileno())
            if _POSIX:
                tmp_path.chmod(_OWNER_ONLY_FILE)
            tmp_path.replace(self._path)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise

    def clear(self) -> None:
        """Remove the stored token if it exists."""
        try:
            self._path.unlink()
        except FileNotFoundError:
            return
