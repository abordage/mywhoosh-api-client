"""Read a ZIP archive with catalog limits. Member names stay out of errors."""

from __future__ import annotations

import io
import zipfile
import zlib
from typing import TYPE_CHECKING

from mywhoosh_api_client._errors import ResponseError

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

MAX_ZIP_FILES = 5000
MAX_ZIP_MEMBER_BYTES = 1 * 1024 * 1024
MAX_ZIP_UNCOMPRESSED_BYTES = 64 * 1024 * 1024
_ARCHIVE_ERRORS = (
    zipfile.BadZipFile,
    zlib.error,
    EOFError,
    NotImplementedError,
    RuntimeError,
    ValueError,
    OSError,
)


def iter_zip_members(
    payload: bytes,
    kind: str,
    keep: Callable[[str], bool],
) -> Iterator[tuple[str, bytes]]:
    """Yield selected file members from a ZIP archive, one at a time."""
    total = 0
    try:
        archive = zipfile.ZipFile(io.BytesIO(payload))
    except zipfile.BadZipFile:
        raise ResponseError(f"{kind} archive is not a ZIP file") from None
    except _ARCHIVE_ERRORS:
        raise ResponseError(f"{kind} archive could not be read") from None
    try:
        with archive:
            infos = archive.infolist()
            if len(infos) > MAX_ZIP_FILES:
                raise ResponseError(f"{kind} archive has too many files")
            for info in infos:
                if info.is_dir() or not keep(info.filename):
                    continue
                raw = _read_member(archive, info, total, kind)
                total += len(raw)
                yield info.filename, raw
    except ResponseError:
        raise
    except _ARCHIVE_ERRORS:
        raise ResponseError(f"{kind} archive could not be read") from None


def _read_member(
    archive: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    total: int,
    kind: str,
) -> bytes:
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
                    raise ResponseError(f"{kind} archive member is too large")
                if total + size > MAX_ZIP_UNCOMPRESSED_BYTES:
                    raise ResponseError(f"{kind} archive contents are too large")
                chunks.append(chunk)
    except ResponseError:
        raise
    except _ARCHIVE_ERRORS:
        raise ResponseError(f"{kind} archive could not be read") from None
    return b"".join(chunks)
