import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from mywhoosh_api_client import Client, Session, TransportError
from mywhoosh_api_client._activities import ACTIVITIES_PATH, DOWNLOAD_PATH
from mywhoosh_api_client._session import MemorySessionStore

ACCESS = "secret-token"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"
WHOOSH_ID = "whoosh-secret"
FILE_URL = "https://files.example.com/activity.fit?sig=recipe"
STARTED = "2026-12-22T10:00:00Z"


def _fit_bytes(marker: bytes = b"ride") -> bytes:
    header = bytearray(14)
    header[0] = 14
    header[4:8] = len(marker).to_bytes(4, "little")
    header[8:12] = b".FIT"
    return bytes(header) + marker + b"\x00\x00"


FIT = _fit_bytes()


def _recipe() -> Callable[..., None]:
    text = (Path(__file__).parents[1] / "docs" / "activities.md").read_text(encoding="utf-8")
    blocks: list[str] = []
    current: list[str] | None = None
    for line in text.splitlines():
        if line.startswith("```python"):
            current = []
            continue
        if current is not None and line.startswith("```"):
            blocks.append("\n".join(current))
            current = None
            continue
        if current is not None:
            current.append(line)
    source = next(block for block in blocks if "def download_new_fits" in block)
    namespace: dict[str, object] = {}
    exec(compile(source, "docs/activities.md", "exec"), namespace)  # noqa: S102
    recipe = namespace["download_new_fits"]
    assert callable(recipe)
    return recipe


def _record(
    activity_id: str,
    *,
    file_id: str | None = "file-1",
) -> dict[str, object]:
    payload: dict[str, object] = {
        "id": activity_id,
        "title": "Morning ride",
        "startDatetime": STARTED,
        "createdAt": STARTED,
    }
    if file_id is not None:
        payload["activityFileId"] = file_id
    return payload


def _page(records: list[dict[str, object]]) -> dict[str, object]:
    return {
        "error": False,
        "code": 200,
        "message": "ok",
        "display": False,
        "data": {
            "results": records,
            "currentPage": 1,
            "totalPages": 1,
            "totalCount": len(records),
        },
    }


class _Server:
    def __init__(self, records: list[dict[str, object]]) -> None:
        self.records = records
        self.downloads: list[str] = []
        self.bad_file_id: str | None = None
        self.drop_after: int | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == ACTIVITIES_PATH:
            return httpx.Response(200, json=_page(self.records))
        if request.url.path == DOWNLOAD_PATH:
            body = json.loads(request.content)
            file_id = str(body["fileId"])
            self.downloads.append(file_id)
            if self.drop_after is not None and len(self.downloads) > self.drop_after:
                raise httpx.ConnectError("down")
            address = f"{FILE_URL}&id={file_id}"
            return httpx.Response(
                200,
                json={"error": False, "code": 200, "data": address},
            )
        file_id = request.url.params.get("id", "")
        if file_id == self.bad_file_id:
            return httpx.Response(200, content=b"not-a-fit")
        return httpx.Response(200, content=FIT)


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> tuple[Client, httpx.Client]:
    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS, whoosh_id=WHOOSH_ID))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(http_client=http_client, session_store=store)
    return client, http_client


def test_recipe_first_run_writes_files_named_by_activity_id(tmp_path: Path) -> None:
    download_new_fits = _recipe()
    server = _Server([_record("act-1", file_id="file-1"), _record("act-2", file_id="file-2")])
    client, http_client = _client(server.handler)
    download_new_fits(client, tmp_path, None)
    assert (tmp_path / "act-1.fit").read_bytes() == FIT
    assert (tmp_path / "act-2.fit").read_bytes() == FIT
    assert server.downloads == ["file-1", "file-2"]
    assert list(tmp_path.glob("*.part")) == []
    client.close()
    http_client.close()


def test_recipe_second_run_skips_existing_files(tmp_path: Path) -> None:
    download_new_fits = _recipe()
    server = _Server([_record("act-1", file_id="file-1")])
    client, http_client = _client(server.handler)
    download_new_fits(client, tmp_path, None)
    download_new_fits(client, tmp_path, None)
    assert server.downloads == ["file-1"]
    client.close()
    http_client.close()


def test_recipe_skips_activity_without_file_id(tmp_path: Path) -> None:
    download_new_fits = _recipe()
    server = _Server(
        [
            _record("act-1", file_id=None),
            _record("act-2", file_id="file-2"),
        ]
    )
    client, http_client = _client(server.handler)
    download_new_fits(client, tmp_path, None)
    assert not (tmp_path / "act-1.fit").exists()
    assert (tmp_path / "act-2.fit").read_bytes() == FIT
    assert server.downloads == ["file-2"]
    client.close()
    http_client.close()


def test_recipe_bad_file_does_not_stop_the_rest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    download_new_fits = _recipe()
    server = _Server(
        [
            _record("act-1", file_id="file-1"),
            _record("act-2", file_id="file-2"),
        ]
    )
    server.bad_file_id = "file-1"
    client, http_client = _client(server.handler)
    download_new_fits(client, tmp_path, None)
    captured = capsys.readouterr()
    assert "act-1" in captured.out
    assert not (tmp_path / "act-1.fit").exists()
    assert (tmp_path / "act-2.fit").read_bytes() == FIT
    assert server.downloads == ["file-1", "file-2"]
    client.close()
    http_client.close()


def test_recipe_interrupt_then_resume(tmp_path: Path) -> None:
    download_new_fits = _recipe()
    server = _Server(
        [
            _record("act-1", file_id="file-1"),
            _record("act-2", file_id="file-2"),
        ]
    )
    server.drop_after = 1
    client, http_client = _client(server.handler)
    with pytest.raises(TransportError):
        download_new_fits(client, tmp_path, None)
    assert (tmp_path / "act-1.fit").read_bytes() == FIT
    assert not (tmp_path / "act-2.fit").exists()
    (tmp_path / ".act-2.fit.part").write_bytes(b"truncated")
    server.drop_after = None
    download_new_fits(client, tmp_path, datetime(2026, 12, 1, tzinfo=UTC))
    assert (tmp_path / "act-2.fit").read_bytes() == FIT
    assert not (tmp_path / ".act-2.fit.part").exists()
    client.close()
    http_client.close()


def test_recipe_does_not_treat_temporary_file_as_downloaded(tmp_path: Path) -> None:
    download_new_fits = _recipe()
    (tmp_path / ".act-1.fit.part").write_bytes(b"truncated")
    server = _Server([_record("act-1", file_id="file-1")])
    client, http_client = _client(server.handler)
    download_new_fits(client, tmp_path, None)
    assert (tmp_path / "act-1.fit").read_bytes() == FIT
    assert server.downloads == ["file-1"]
    client.close()
    http_client.close()
