import os
from pathlib import Path

import pytest

from mywhoosh_api_client.errors import TokenStoreError
from mywhoosh_api_client.tokens import FileTokenStore

posix_only = pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")


def test_missing_file_loads_as_none(tmp_path: Path) -> None:
    store = FileTokenStore(tmp_path / "token")
    assert store.load() is None


def test_save_then_load_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "tokens" / "token"
    store = FileTokenStore(path)
    store.save("session-token")
    assert store.load() == "session-token"
    if os.name != "nt":
        assert path.stat().st_mode & 0o777 == 0o600
        assert path.parent.stat().st_mode & 0o777 == 0o700


def test_save_replaces_the_previous_token(tmp_path: Path) -> None:
    store = FileTokenStore(tmp_path / "token")
    store.save("first")
    store.save("second")
    assert store.load() == "second"


def test_clear_removes_the_file(tmp_path: Path) -> None:
    store = FileTokenStore(tmp_path / "token")
    store.save("session-token")
    store.clear()
    store.clear()
    assert store.load() is None


@posix_only
def test_load_rejects_a_file_readable_by_others(tmp_path: Path) -> None:
    path = tmp_path / "token"
    store = FileTokenStore(path)
    store.save("session-token")
    path.chmod(0o644)
    with pytest.raises(TokenStoreError, match="wider than 0600"):
        store.load()


def test_load_accepts_a_file_without_a_trailing_newline(tmp_path: Path) -> None:
    path = tmp_path / "token"
    path.write_text("session-token", encoding="utf-8")
    if os.name != "nt":
        path.chmod(0o600)
    store = FileTokenStore(path)
    assert store.load() == "session-token"


@pytest.mark.parametrize("contents", ["\n", " session-token\n", "session-token\nextra\n"])
def test_load_rejects_a_file_that_is_not_one_token(tmp_path: Path, contents: str) -> None:
    path = tmp_path / "token"
    path.write_text(contents, encoding="utf-8")
    if os.name != "nt":
        path.chmod(0o600)
    store = FileTokenStore(path)
    with pytest.raises(TokenStoreError, match="single token"):
        store.load()


@pytest.mark.parametrize("token", ["", " leading", "trailing ", "two\nlines"])
def test_save_rejects_a_token_that_is_not_one_line(tmp_path: Path, token: str) -> None:
    store = FileTokenStore(tmp_path / "token")
    with pytest.raises(TokenStoreError, match="single non-empty line"):
        store.save(token)


@posix_only
def test_save_replaces_a_world_readable_file(tmp_path: Path) -> None:
    path = tmp_path / "token"
    path.write_text("old-token\n", encoding="utf-8")
    path.chmod(0o644)
    store = FileTokenStore(path)
    store.save("session-token")
    assert store.load() == "session-token"
    assert path.stat().st_mode & 0o777 == 0o600


def test_save_keeps_the_previous_token_when_replace_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "token"
    store = FileTokenStore(path)
    store.save("first")

    def fail_replace(src: Path, dst: Path) -> None:
        raise OSError("replace failed")

    monkeypatch.setattr(os, "replace", fail_replace)
    with pytest.raises(OSError, match="replace failed"):
        store.save("second")
    assert path.read_text(encoding="utf-8") == "first\n"
    assert list(tmp_path.glob(".token.*")) == []


def test_repr_does_not_include_the_token(tmp_path: Path) -> None:
    store = FileTokenStore(tmp_path / "token")
    store.save("session-token")
    rendered = repr(store)
    assert "session-token" not in rendered
    assert "FileTokenStore" in rendered
