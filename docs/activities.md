# Activities and FIT

## List

`list_activities` returns one page, newest first.

The server chooses the page size. A page after the last page raises
`ResponseError`, not an empty list.

`distance_km` is kilometres. `duration` is the value reported by the server
and may differ from the duration shown in the official app.

## All activities

`iter_activities` yields every activity and requests the next page only when
the caller reads further. The whole list is `list(client.iter_activities())`.

The first request is sent on the first `next()`. Reading stops when the
requested page is greater than or equal to `total_pages`, or when a page is
empty. A repeated `id` is skipped.

If an activity is deleted while reading, a record can be skipped or the next
request can raise `ResponseError`. Start the read again in that case.

## FIT file

`download_fit` returns the original FIT bytes of one activity. The activity
must have `activity_file_id`. The session must contain `whoosh_id`.

The method asks the API for a new file address on every call and does not keep
that address. The file host does not receive the access token. Only `https` on
port 443 is accepted.

The method checks the FIT header size and the declared length. It does not
verify the CRC. A GPX or XML body raises `ResponseError`. The file size limit
is 32 MiB.

## File address in the log

`httpx` writes the request address at INFO. A signed file address can then
appear in the application log. The library does not change that logger.

To keep the address out of the log:

```python
import logging

logging.getLogger("httpx").setLevel(logging.WARNING)
```

Live checks of the activity list and FIT download are listed in
[live verification](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/live-verification.md).
