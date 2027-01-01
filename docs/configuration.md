# Configuration

`Client` is synchronous. One request runs at a time.

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `http_client` | `httpx.Client` or `None` | `None` | HTTP client to use. `None` creates a client that `close()` shuts down. An injected client stays open. |
| `timeout` | `httpx.Timeout`, `float` or `None` | 30 seconds, connect 10 seconds | Timeout for each request. `None` uses the default, it does not disable the timeout. |
| `session_store` | `SessionStore` or `None` | `MemorySessionStore` | Where the device id, tokens and `whoosh_id` are kept. |
| `platform` | `str` | `Android` | Platform name sent at login. |
| `device_name` | `str` | `mywhoosh-api-client` | Device name shown in the confirmation email and the device list. |
| `user_agent_prefix` | `str` or `None` | `None` | Optional `name/version` prefix, with an optional contact comment, prepended to the library User-Agent. |
| `username` | `str` or `None` | `None` | Account email for automatic login. Pass both `username` and `password`, or neither. |
| `password` | `str` or `None` | `None` | Account password for automatic login. Kept in memory until `logout()` or `close()`. |
| `cache` | `Cache` or `None` | `None` | Optional cache for FIT files, activity summaries and catalogs. `None` disables the cache. |
| `catalog_max_age` | `timedelta` | one day | How long catalog entries stay valid. Used only when `cache` is set. |

`platform` and `device_name` must be non-empty and must not have surrounding spaces. An invalid `user_agent_prefix` or a negative `catalog_max_age` raises `ValueError`. `username` and `password` must both be unset, or both be non-empty strings.

Redirects are not followed, even when an injected `http_client` would follow them.
