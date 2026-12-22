# Configuration

`Client` is synchronous. One request runs at a time.

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `http_client` | `httpx.Client` or `None` | `None` | HTTP client to use. `None` creates a client that `close()` shuts down. An injected client stays open. |
| `timeout` | `httpx.Timeout`, `float` or `None` | 30 seconds, connect 10 seconds | Timeout for each request. |
| `session_store` | `SessionStore` or `None` | in-memory store | Where the device id, token and `whoosh_id` are kept. |
| `platform` | `str` | `Android` | Platform name sent at login. |
| `device_name` | `str` | `mywhoosh-api-client` | Device name shown in the confirmation email and the device list. |
| `user_agent_prefix` | `str` or `None` | `None` | Optional `name/version` prefix, with an optional contact comment, prepended to the library User-Agent. |
| `reauth_on_401` | `bool` | `False` | If true, one automatic login after a rejected token, then one retry of the same call. Works only after `login()` in the same process. |

`platform` and `device_name` must be non-empty and must not have surrounding spaces. An invalid `user_agent_prefix` raises `ValueError`.

Paths used by the client must be relative. An absolute URL is rejected so the token cannot be sent to another host. Redirects are not followed, even when an injected `http_client` would follow them.
