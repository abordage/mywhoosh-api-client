# Activities and FIT

## List

`list_activities` returns one page, newest first. `page` defaults to 1. `limit` defaults to 20.

`limit` is a hint: the server may return a different number of activities.

A page after the last page raises `RequestRefusedError`, not an empty list.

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
| `Activity.sport_type` | `cycling` or `unknown` |
| `Activity.route_name` | text |
| `Activity.started_at` | datetime |
| `Activity.created_at` | datetime |
| `Activity.distance_km` | km |
| `Activity.duration` | `timedelta` |
| `Activity.activity_file_id` | identifier |
| `Activity.average_power_watts` | W |
| `Activity.average_heart_rate_bpm` | bpm |
| `Activity.elevation_m` | m |
| `ActivityPage.activities` | tuple |
| `ActivityPage.current_page` | page number |
| `ActivityPage.total_pages` | count |
| `ActivityPage.total_count` | count |

A field the server omits is `None`; `id` and `activities` are always set. An unknown sport name is `unknown`. `type` stays the server string.

If an optional field has an invalid value, that field is `None` and the rest of the record is kept. The library writes a `WARNING` on logger `mywhoosh_api_client` with the field name and the number of records on that page. The log does not include the value or the activity id. A missing or invalid `id`, a record that is not an object, a missing `results` list, or invalid page counters still raise `ResponseError`. Constructing `Activity` yourself still rejects invalid values. `duration` accepts a `timedelta` and the ISO 8601 string from `model_dump_json`. A negative duration is rejected.

`distance_km` is kilometres. `duration` is the value reported by the server and may differ from the duration shown in the official app. `average_power_watts` keeps zero. `average_heart_rate_bpm` is `None` when the server sends zero, because that means no heart-rate sensor. `elevation_m` is elevation gain in metres, not altitude above sea level, and keeps zero. A missing metric is `None`.

## All activities

`iter_activities` yields activities and requests the next page only when the caller reads further. The whole list is `list(client.iter_activities())`.

`since` keeps activities whose `started_at` is at or after that instant. The bound is inclusive. `since` must be a datetime with a timezone. `since=None` reads the full list. If `started_at` is missing, `created_at` is used; if both are missing, the activity is yielded.

Reading stops as soon as older activities are reached.

Pages are requested as you read. An activity that appears twice is returned once.

Incomplete paging data raises `ResponseError`.

If an activity is deleted while reading, a record can be skipped or the next request can raise `RequestRefusedError` or `ResponseError`. Start the read again in that case.

To download new FIT files, keep them in one folder. The folder is the state: a file that is already there is skipped, and no request is sent for that activity. `since=None` reads every activity. A later run can pass a recent window.

```python
from datetime import datetime
from pathlib import Path

from mywhoosh_api_client import Client, RequestRefusedError, ResponseError


def download_new_fits(client: Client, folder: Path, since: datetime | None) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for activity in client.iter_activities(since=since):
        path = folder / f"{activity.id}.fit"
        if path.exists():
            continue
        if not activity.activity_file_id:
            continue
        try:
            payload = client.download_fit(activity)
        except (RequestRefusedError, ResponseError) as error:
            print(activity.id, error)
            continue
        temporary = path.with_name(f".{activity.id}.fit.part")
        temporary.write_bytes(payload)
        temporary.replace(path)
```

```python
from datetime import UTC, datetime, timedelta

folder = Path("fits")
download_new_fits(client, folder, datetime.now(UTC) - timedelta(days=30))
```

The call above looks at the last 30 days. An activity without `activity_file_id` is skipped: the file may appear later, and the next run checks again. If one file raises `RequestRefusedError` or `ResponseError`, the recipe prints `activity.id` and the error, then continues. The next run tries that file again. Other errors are not caught. The bytes are written to a temporary file beside the destination and then renamed, so an interrupted run does not leave a truncated FIT that the next run would treat as downloaded.

A program with a database can store `Activity.id` and pass `since` with a margin. An activity uploaded late and older than `since` is not returned.

## Summary

`get_activity_summary` returns the server summary of one activity. Pass an `Activity` or a string `activity_file_id`. The string is the file identifier, not `Activity.id`. An `Activity` must have `activity_file_id`. The session does not need `whoosh_id`. This is a separate request for each activity. The returned summary includes `activity_file_id`. The server does not send that field; the client sets it. With a cache, a complete summary is stored and a later hit sends no request. See [Cache](cache.md).

```python
activity = client.list_activities().activities[0]
summary = client.get_activity_summary(activity)
print(summary.normalized_power_watts, summary.tss)
```

If the file identifier was saved earlier and the list does not need to be read again:

```python
summary = client.get_activity_summary("saved-activity-file-id")
```

| Field | Unit |
| --- | --- |
| `ActivitySummary.activity_file_id` | identifier |
| `ActivitySummary.normalized_power_watts` | W |
| `ActivitySummary.work_kj` | kJ |
| `ActivitySummary.tss` | score |
| `ActivitySummary.intensity_factor` | fraction |
| `ActivitySummary.average_watts_per_kg` | W/kg |

A field the server omits or sends as `null` is `None`. Zero is kept. `intensity_factor` is Normalized Power divided by FTP; 0.82 means 82% of FTP. `tss` is Training Stress Score. `work_kj` is work for the whole ride. `intensity_factor` and `tss` are the values reported by the server.

A value of the wrong type, a negative value or a non-finite value raises `ResponseError`. If `data` is not an object, or none of the five fields is present, the call also raises `ResponseError`.

## FIT file

`download_fit` returns the original FIT bytes of one activity. Pass an `Activity` or a string `activity_file_id`. The string is the file identifier, not `Activity.id`. An `Activity` must have `activity_file_id`. The session must contain `whoosh_id`.

```python
from pathlib import Path

activity = client.list_activities().activities[0]
Path("activity.fit").write_bytes(client.download_fit(activity))
```

If the file identifier was saved earlier and the list does not need to be read again:

```python
from pathlib import Path

Path("activity.fit").write_bytes(client.download_fit("saved-activity-file-id"))
```

Without a cache the method asks for a new file address on every call and does not keep that address. With a cache, a hit returns the stored FIT bytes and sends no request. The file host does not receive the access token. See [Cache](cache.md).

The method checks the FIT header size and the declared length. It does not check the CRC. A GPX or XML body raises `ResponseError`. The file size limit is 32 MiB.

## File address in the log

`httpx` writes the request address at INFO. A signed file address can then appear in the application log. The library does not change that logger.

To keep the address out of the log:

```python
import logging

logging.getLogger("httpx").setLevel(logging.WARNING)
```
