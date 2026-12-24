# Testing without the network

A program that uses this library can be checked without a live account. Pass an `httpx.Client` with `httpx.MockTransport`, and keep the session in `MemorySessionStore`.

Save a `Session` with a device id and an access token before the first call. `list_activities` needs the token. The values below are placeholders.

The library tests run the example on this page.

```python
import httpx

from mywhoosh_api_client import Client, MemorySessionStore, Session


def handler(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "error": False,
            "code": 200,
            "message": "ok",
            "display": False,
            "data": {
                "results": [{"id": "activity-1", "title": "Morning ride"}],
                "currentPage": 1,
                "totalPages": 1,
                "totalCount": 1,
            },
        },
    )


store = MemorySessionStore()
store.save(
    Session(
        device_id="00000000-0000-0000-0000-0000000000aa",
        access_token="token",
    )
)
http_client = httpx.Client(transport=httpx.MockTransport(handler))
with Client(http_client=http_client, session_store=store) as client:
    page = client.list_activities()
    for activity in page.activities:
        print(activity.id, activity.title)
http_client.close()
```

`MemorySessionStore` keeps the session only in memory. A real program still needs a persistent store: see [Sessions and devices](sessions.md).
