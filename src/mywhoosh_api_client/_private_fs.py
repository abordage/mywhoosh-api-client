"""Owner-only files. The caller chooses the path."""

from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path

OWNER_ONLY_FILE = 0o600
OWNER_ONLY_DIR = 0o700
GROUP_OR_OTHER = stat.S_IRWXG | stat.S_IRWXO
POSIX = os.name != "nt"


def write_owner_only_file(path: Path, content: bytes) -> None:
    """Write ``content`` to ``path`` through a temporary file and replace."""
    parent = path.parent
    created_parent = not parent.exists()
    parent.mkdir(mode=OWNER_ONLY_DIR, parents=True, exist_ok=True)
    if created_parent and POSIX:
        parent.chmod(OWNER_ONLY_DIR)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if POSIX:
            tmp_path.chmod(OWNER_ONLY_FILE)
        tmp_path.replace(path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
