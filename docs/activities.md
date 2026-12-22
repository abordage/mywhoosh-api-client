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

| Field | Unit | `None` when |
| --- | --- | --- |
| `Activity.id` | identifier | never |
| `Activity.title` | text | missing |
| `Activity.type` | text | missing |
| `Activity.sport_type` | text | missing |
| `Activity.route_name` | text | missing |
| `Activity.started_at` | datetime | missing |
| `Activity.created_at` | datetime | missing |
| `Activity.distance_km` | km | missing |
| `Activity.duration` | `timedelta` | missing |
| `Activity.activity_file_id` | identifier | missing or empty |
| `ActivityPage.activities` | tuple | never |
| `ActivityPage.current_page` | page number | omitted by the server |
| `ActivityPage.total_pages` | count | omitted by the server |
| `ActivityPage.total_count` | count | omitted by the server |

`distance_km` is kilometres. `duration` is the value reported by the server and may differ from the duration shown in the official app.

## All activities

`iter_activities` yields every activity and requests the next page only when the caller reads further. The whole list is `list(client.iter_activities())`.

The first request is sent on the first `next()`. Reading stops when the requested page is greater than or equal to `total_pages`, or when a page is empty. A repeated `id` is skipped.

A non-empty page without `total_pages`, or with a `current_page` that does not match the requested page, raises `ResponseError`.

If an activity is deleted while reading, a record can be skipped or the next request can raise `ResponseError`. Start the read again in that case.

## FIT file

`download_fit` returns the original FIT bytes of one activity. The activity must have `activity_file_id`. The session must contain `whoosh_id`.

```python
fit_bytes = client.download_fit(activity)
print(len(fit_bytes))
```

The method asks for a new file address on every call and does not keep that address. The file host does not receive the access token. Only `https` on port 443 is accepted.

The method checks the FIT header size and the declared length. It does not check the CRC. A GPX or XML body raises `ResponseError`. The file size limit is 32 MiB.

## File address in the log

`httpx` writes the request address at INFO. A signed file address can then appear in the application log. The library does not change that logger.

To keep the address out of the log:

```python
import logging

logging.getLogger("httpx").setLevel(logging.WARNING)
```
