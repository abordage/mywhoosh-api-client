import json
import os
from pathlib import Path

import pytest

from mywhoosh_api_client import FileSessionStore, MemorySessionStore, Session, SessionStoreError

posix_only = pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"
ACCESS = "stored-value"
FIRST = "first"
SECOND = "second"
LEADING = " leading"
TRAILING = "trailing "
TWO_LINES = "two\nlines"


def _session(*, value: str | None = ACCESS) -> Session:
    return Session(device_id=DEVICE_ID, access_token=value)


def test_memory_session_store_keeps_one_session() -> None:
    store = MemorySessionStore()
    assert store.load() is None
    store.save(_session())
    assert store.load() == _session()
    store.clear()
    assert store.load() is None
    assert repr(store) == "MemorySessionStore()"
    assert ACCESS not in repr(store)


def test_missing_file_loads_as_none(tmp_path: Path) -> None:
    store = FileSessionStore(tmp_path / "session")
    assert store.load() is None


def test_save_then_load_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "sessions" / "session"
    store = FileSessionStore(path)
    store.save(_session())
    loaded = store.load()
    assert loaded == _session()
    if os.name != "nt":
        assert path.stat().st_mode & 0o777 == 0o600
        assert path.parent.stat().st_mode & 0o777 == 0o700


def test_save_replaces_the_previous_session(tmp_path: Path) -> None:
    store = FileSessionStore(tmp_path / "session")
    store.save(_session(value=FIRST))
    store.save(_session(value=SECOND))
    loaded = store.load()
    assert loaded is not None
    assert loaded.access_token == SECOND
    assert loaded.device_id == DEVICE_ID


def test_clear_removes_the_file(tmp_path: Path) -> None:
    store = FileSessionStore(tmp_path / "session")
    store.save(_session())
    store.clear()
    store.clear()
    assert store.load() is None


@posix_only
def test_load_rejects_a_file_readable_by_others(tmp_path: Path) -> None:
    path = tmp_path / "session"
    store = FileSessionStore(path)
    store.save(_session())
    path.chmod(0o644)
    with pytest.raises(SessionStoreError, match="wider than 0600"):
        store.load()


@pytest.mark.parametrize(
    "contents",
    [
        "stored-value\n",
        "{",
        "[]\n",
        '{"version": 2, "device_id": "00000000-0000-0000-0000-0000000000aa"}\n',
        '{"version": 1}\n',
        '{"version": 1, "device_id": 1, "access_token": null}\n',
        '{"version": 1, "device_id": "00000000-0000-0000-0000-0000000000aa", "access_token": 1}\n',
        '{"version": 1, "device_id": "", "access_token": null}\n',
    ],
)
def test_load_rejects_a_damaged_or_old_file(tmp_path: Path, contents: str) -> None:
    path = tmp_path / "session"
    path.write_text(contents, encoding="utf-8")
    if os.name != "nt":
        path.chmod(0o600)
    store = FileSessionStore(path)
    with pytest.raises(SessionStoreError) as caught:
        store.load()
    assert DEVICE_ID not in str(caught.value)
    assert ACCESS not in str(caught.value)
    assert "stored-value" not in str(caught.value)
    if contents in {"stored-value\n", "{"}:
        assert caught.value.__cause__ is None
        assert caught.value.__context__ is None


def test_load_wraps_an_os_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "session"
    store = FileSessionStore(path)
    store.save(_session())

    def fail_read(_self: Path, *_args: object, **_kwargs: object) -> str:
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "read_text", fail_read)
    with pytest.raises(SessionStoreError, match="could not be read") as caught:
        store.load()
    assert str(path) not in str(caught.value)
    assert DEVICE_ID not in str(caught.value)
    assert ACCESS not in str(caught.value)


def test_load_rejects_non_utf8(tmp_path: Path) -> None:
    path = tmp_path / "session"
    path.write_bytes(b"\x80abc")
    if os.name != "nt":
        path.chmod(0o600)
    store = FileSessionStore(path)
    with pytest.raises(SessionStoreError, match="not valid JSON") as caught:
        store.load()
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


@pytest.mark.parametrize(
    "session",
    [
        Session(device_id=""),
        Session(device_id=" leading"),
        Session(device_id="trailing "),
        Session(device_id="two\nlines"),
        Session(device_id=DEVICE_ID, access_token=""),
        Session(device_id=DEVICE_ID, access_token=LEADING),
        Session(device_id=DEVICE_ID, access_token=TRAILING),
        Session(device_id=DEVICE_ID, access_token=TWO_LINES),
        Session(device_id=DEVICE_ID, whoosh_id=""),
        Session(device_id=DEVICE_ID, whoosh_id=LEADING),
        Session(device_id=DEVICE_ID, whoosh_id=TRAILING),
        Session(device_id=DEVICE_ID, whoosh_id=TWO_LINES),
        Session(device_id=DEVICE_ID, refresh_token=""),
        Session(device_id=DEVICE_ID, refresh_token=LEADING),
        Session(device_id=DEVICE_ID, refresh_token=TRAILING),
        Session(device_id=DEVICE_ID, refresh_token=TWO_LINES),
    ],
)
def test_save_rejects_a_session_that_is_not_one_line(tmp_path: Path, session: Session) -> None:
    store = FileSessionStore(tmp_path / "session")
    with pytest.raises(SessionStoreError, match="single non-empty line"):
        store.save(session)


@posix_only
def test_save_replaces_a_world_readable_file(tmp_path: Path) -> None:
    path = tmp_path / "session"
    path.write_text("old-value\n", encoding="utf-8")
    path.chmod(0o644)
    store = FileSessionStore(path)
    store.save(_session())
    assert store.load() == _session()
    assert path.stat().st_mode & 0o777 == 0o600


def test_save_keeps_the_previous_session_when_replace_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "session"
    store = FileSessionStore(path)
    store.save(_session(value=FIRST))

    def fail_replace(_self: Path, _target: Path) -> None:
        raise OSError("replace failed")

    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(SessionStoreError, match="could not be written") as caught:
        store.save(_session(value=SECOND))
    assert str(path) not in str(caught.value)
    assert DEVICE_ID not in str(caught.value)
    assert FIRST not in str(caught.value)
    assert SECOND not in str(caught.value)
    loaded = store.load()
    assert loaded is not None
    assert loaded.access_token == FIRST
    assert list(tmp_path.glob(".session.*")) == []


def test_repr_does_not_include_session_values(tmp_path: Path) -> None:
    store = FileSessionStore(tmp_path / "session")
    session = _session()
    store.save(session)
    rendered = repr(store) + repr(session)
    assert ACCESS not in rendered
    assert DEVICE_ID not in rendered
    assert "FileSessionStore" in rendered
    payload = json.loads((tmp_path / "session").read_text(encoding="utf-8"))
    assert payload["version"] == 1
    assert payload["device_id"] == DEVICE_ID


WHOOSH_ID = "whoosh-secret"


def test_old_file_without_optional_fields_loads(tmp_path: Path) -> None:
    path = tmp_path / "session"
    path.write_text(
        '{"version":1,"device_id":"00000000-0000-0000-0000-0000000000aa","access_token":"stored-value"}\n',
        encoding="utf-8",
    )
    if os.name != "nt":
        path.chmod(0o600)
    loaded = FileSessionStore(path).load()
    assert loaded is not None
    assert loaded.device_id == DEVICE_ID
    assert loaded.access_token == ACCESS
    assert loaded.whoosh_id is None
    assert loaded.refresh_token is None


def test_whoosh_id_round_trip_stays_out_of_repr(tmp_path: Path) -> None:
    store = FileSessionStore(tmp_path / "session")
    session = Session(device_id=DEVICE_ID, access_token=ACCESS, whoosh_id=WHOOSH_ID)
    store.save(session)
    loaded = store.load()
    assert loaded == session
    rendered = repr(store) + repr(session)
    assert WHOOSH_ID not in rendered
    assert ACCESS not in rendered
    assert DEVICE_ID not in rendered


def test_load_rejects_a_non_string_whoosh_id(tmp_path: Path) -> None:
    path = tmp_path / "session"
    path.write_text(
        '{"version":1,"device_id":"00000000-0000-0000-0000-0000000000aa",'
        '"access_token":"stored-value","whoosh_id":1}\n',
        encoding="utf-8",
    )
    if os.name != "nt":
        path.chmod(0o600)
    with pytest.raises(SessionStoreError, match="whoosh id is not a string") as caught:
        FileSessionStore(path).load()
    assert WHOOSH_ID not in str(caught.value)
    assert ACCESS not in str(caught.value)


def test_refresh_token_round_trip_stays_out_of_repr(tmp_path: Path) -> None:
    store = FileSessionStore(tmp_path / "session")
    session = Session(device_id=DEVICE_ID, access_token=ACCESS, refresh_token=SECOND)
    store.save(session)
    assert store.load() == session
    assert SECOND not in repr(store) + repr(session)


def test_load_rejects_a_non_string_refresh_token(tmp_path: Path) -> None:
    path = tmp_path / "session"
    path.write_text(
        '{"version":1,"device_id":"00000000-0000-0000-0000-0000000000aa","refresh_token":1}\n',
        encoding="utf-8",
    )
    if os.name != "nt":
        path.chmod(0o600)
    with pytest.raises(SessionStoreError, match="refresh token is not a string") as caught:
        FileSessionStore(path).load()
    assert DEVICE_ID not in str(caught.value)
