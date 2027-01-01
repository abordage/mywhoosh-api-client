# Cache

The cache is off by default. Pass a `Cache` to reuse FIT files, activity summaries and catalogs.

```python
from datetime import timedelta
from pathlib import Path

from mywhoosh_api_client import Client, FileCache, FileSessionStore

store = FileSessionStore(Path.home() / ".config" / "my-app" / "mywhoosh-session")
cache = FileCache(Path.home() / ".cache" / "my-app" / "mywhoosh-cache")
with Client(
    session_store=store,
    cache=cache,
    catalog_max_age=timedelta(days=1),
    device_name="my-app",
) as client:
    workouts = client.list_workouts()
```

`catalog_max_age` defaults to one day. FIT files and summaries do not expire.

## What is stored

| Data | Method | Lifetime |
| --- | --- | --- |
| FIT file | `download_fit` | no expiry |
| Activity summary | `get_activity_summary` | no expiry |
| Workout catalog | `list_workouts` | `catalog_max_age` |
| Route catalog | `list_routes` | `catalog_max_age` |
| Achievement catalog | `list_achievements` | `catalog_max_age` |

The activity list, profile, calendar, favorites, custom workouts, free slots and achievement progress are never cached. Those values change.

The cache stores the original server bytes, not models. A later library version can read new fields from the same bytes. A summary is stored only when all five metrics are present. Right after a ride the server may not have finished every metric.

A cache hit sends no request. Login and a session are not required, except for `list_achievements`: it requests progress on every call. Argument checks still run first.

A damaged entry is a miss: the client requests the server again and replaces the entry. A refused or unreadable server response is not stored.

The cache is an optimization. If the folder cannot be read or written, the method returns the server response and the library writes a `WARNING` on logger `mywhoosh_api_client`. The log does not include the path, the key or the stored values. A custom cache reports a storage failure as `OSError`. Other exceptions leave the client method.

`logout()` and `close()` do not clear the cache. The folder holds ride data. Treat it like the session file. The cache size is not limited. FIT files and summaries stay until `clear()`.

## File cache

`FileCache(path)` stores one file per entry in `path`. The file name is the SHA-256 of the key. `activity_file_id` does not appear in the path.

On POSIX each file is written with mode `0600`, and the folder is created with mode `0700`. The write goes through a temporary file and a replace. On Windows those mode bits are not available.

`clear()` deletes only the files this cache created. Other files in the folder stay.

## Custom cache

A custom cache implements `load` and `save`:

```python
from datetime import UTC, datetime, timedelta


class AppCache:
    def __init__(self) -> None:
        self._entries: dict[str, tuple[datetime, bytes]] = {}

    def load(self, key: str, *, max_age: timedelta | None) -> bytes | None:
        stored = self._entries.get(key)
        if stored is None:
            return None
        saved_at, content = stored
        if max_age is not None and datetime.now(UTC) - saved_at > max_age:
            return None
        return content

    def save(self, key: str, content: bytes) -> None:
        self._entries[key] = (datetime.now(UTC), content)
```

`max_age` is `None` for FIT files and summaries. For catalogs it is `catalog_max_age`. The library tests run this example.

## Summaries for new rides

Read the activity list on every run. Ask for a summary only for rides that have a file id. With a cache, a later run requests summaries only for rides that were not stored yet.

```python
from datetime import datetime

from mywhoosh_api_client import Client


def summaries_since(client: Client, since: datetime | None) -> None:
    for activity in client.iter_activities(since=since):
        if not activity.activity_file_id:
            continue
        summary = client.get_activity_summary(activity)
        print(activity.id, summary.tss)
```

The FIT download recipe in [Activities and FIT](activities.md) still writes files with readable names. The cache does not replace that folder.
