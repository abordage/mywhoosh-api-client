# Activities and FIT

## List

`list_activities` returns one page, newest first. `page` defaults to 1. `limit` defaults to 20.

`limit` is a hint: the server may return a different number of activities.

A page after the last page raises `ResponseError`, not an empty list.

```python
page = client.list_activities()
for activity in page.activities:
    print(activity.id, activity.title, activity.distance_km, activity.duration)
```

## Fields

| Field | Unit |
| --- | --- |
| `Activity.id` | identifier |
| `Activity.title` | text |
| `Activity.type` | text |
| `Activity.sport_type` | text |
| `Activity.route_name` | text |
| `Activity.started_at` | datetime |
| `Activity.created_at` | datetime |
| `Activity.distance_km` | km |
| `Activity.duration` | `timedelta` |
| `Activity.activity_file_id` | identifier |
| `ActivityPage.activities` | tuple |
| `ActivityPage.current_page` | page number |
| `ActivityPage.total_pages` | count |
| `ActivityPage.total_count` | count |

A field the server omits is `None`; `id` and `activities` are always set.

`distance_km` is kilometres. `duration` is the value reported by the server and may differ from the duration shown in the official app.

## All activities

`iter_activities` yields activities and requests the next page only when the caller reads further. The whole list is `list(client.iter_activities())`.

`since` keeps activities whose `started_at` is at or after that instant. The bound is inclusive. `since` must be a datetime with a timezone. `since=None` reads the full list, including the first sync when no date has been saved yet. If `started_at` is missing, `created_at` is used; if both are missing, the activity is yielded.

Reading stops as soon as older activities are reached.

Pages are requested as you read. An activity that appears twice is returned once.

Incomplete paging data raises `ResponseError`.

If an activity is deleted while reading, a record can be skipped or the next request can raise `ResponseError`. Start the read again in that case.

To sync new activities, save `started_at` of the newest activity, pass it as `since` on the next run, and skip identifiers already stored: the bound is inclusive, so the last known activity is returned again. An activity uploaded late can have `started_at` older than `since` and will not appear; keep a date margin for that case.

```python
from datetime import datetime

known_ids: set[str] = set()
since: datetime | None = None  # first run reads every activity

for activity in client.iter_activities(since=since):
    if since is None:
        since = activity.started_at
    if activity.id in known_ids:
        continue
    known_ids.add(activity.id)
    print(activity.id, activity.started_at)
```

## FIT file

`download_fit` returns the original FIT bytes of one activity. The activity must have `activity_file_id`. The session must contain `whoosh_id`.

```python
from pathlib import Path

activity = client.list_activities().activities[0]
Path("activity.fit").write_bytes(client.download_fit(activity))
```

The method asks for a new file address on every call and does not keep that address. The file host does not receive the access token.

The method checks the FIT header size and the declared length. It does not check the CRC. A GPX or XML body raises `ResponseError`. The file size limit is 32 MiB.

## File address in the log

`httpx` writes the request address at INFO. A signed file address can then appear in the application log. The library does not change that logger.

To keep the address out of the log:

```python
import logging

logging.getLogger("httpx").setLevel(logging.WARNING)
```
