# Sessions and devices

## First login

Close the official MyWhoosh app before logging in with this client. Keep the session after the first successful login.

On the first login the client raises `DeviceTrustError`. Approve the device from the MyWhoosh email, then run the program again with the same session store.

Keep that session. A saved device id does not need another confirmation email.

## Login recipe

```python
import os
from pathlib import Path

from mywhoosh_api_client import (
    Client,
    DeviceTrustError,
    FileSessionStore,
    SessionBusyError,
)

store = FileSessionStore(Path.home() / ".config" / "my-app" / "mywhoosh-session")
with Client(
    session_store=store,
    device_name="my-app",
    username=os.environ["MYWHOOSH_USERNAME"],
    password=os.environ["MYWHOOSH_PASSWORD"],
) as client:
    try:
        page = client.list_activities()
    except DeviceTrustError:
        raise SystemExit("Approve the device from the MyWhoosh email, then run again.") from None
    except SessionBusyError:
        raise SystemExit("Close the official app, wait, then run again.") from None
    for activity in page.activities:
        print(activity.id, activity.title, activity.distance_km, activity.duration)
```

## Password

Pass the email and password to `Client` or to `login`. The library never reads them from anywhere else.

A published application must not collect other people's MyWhoosh passwords.

The application may read the email and password from the environment and pass them to `Client`. Environment variables are visible to other processes of the same user. A service should read a `0600` file or systemd credentials instead.

When `username` and `password` are passed to `Client`, the password stays in memory until `logout()` or `close()`. One session store belongs to one account.

## Session store

Store the session under the application's own path, for example `~/.config/my-app/mywhoosh-session`. Two applications that share one path share one device id and one token.

A new device id is saved before the login request. After the device is approved, log in again with the same store.

An account allows at most 5 devices. Without a persistent `SessionStore` each run is a new device and a new confirmation email. The default store is `MemorySessionStore` and keeps the device id only in memory.

The session holds the device id, the access token, the refresh token and `whoosh_id`.

`download_fit`, `get_profile`, `update_profile`, `list_achievements`, `list_favorite_workouts`, `add_favorite_workout` and `remove_favorite_workout` need `whoosh_id`. A custom `SessionStore` must save that field. If it is missing, log in again with a store that keeps `whoosh_id`. A missing token or `whoosh_id` raises `AuthenticationError`.

On POSIX the session file is written with mode `0600`, and a file that is readable by group or others is refused. On Windows those mode bits are not available: the file is protected by the permissions of the user profile.

Treat the session file like a password. Do not commit it.

To remove the device, unlink it in the MyWhoosh app under Logged-in devices, then delete the file.

The library does not write passwords, tokens, device ids, `whoosh_id` or the file address to logs or to `repr`. `httpx` can log the file address: see [File address in the log](activities.md#file-address-in-the-log).

## Custom store

A custom store implements `load`, `save` and `clear`:

```python
from mywhoosh_api_client import Session


class AppSessionStore:
    def __init__(self) -> None:
        self._session: Session | None = None

    def load(self) -> Session | None:
        return self._session

    def save(self, session: Session) -> None:
        self._session = session

    def clear(self) -> None:
        self._session = None
```

Keep `device_id`, `access_token`, `refresh_token` and `whoosh_id`. A store that drops `whoosh_id` cannot use the methods that need it. A store that drops `refresh_token` cannot refresh the session.

## Token and re-login

`has_access_token` reports whether a token is stored. It does not check expiry or revocation. Creating `Client` and calling `has_access_token()` send no request.

Without `username` and `password`, a missing or rejected token raises `AuthenticationError`. The client does not log in.

With both values, the client logs in when a method needs a session and the token is missing, when a method needs `whoosh_id` and that field is missing, or when the server rejects the token. Profile methods also treat HTTP 426 as a rejected token. Method arguments are checked first. `iter_activities` logs in when the first record is read.

One method call logs in at most once. A failed automatic login with `AuthenticationError` or `DeviceTrustError` is remembered: the next call that needs a login raises the same error without a request. `SessionBusyError`, HTTP 429, `APIError`, `TransportError`, `RequestRefusedError` and `ResponseError` are not remembered.

`login()` always sends a request. A successful login clears a remembered error. If the client was created with credentials, that login replaces them. If it was created without credentials, `login()` does not keep the password. A failed `login()` leaves the client state unchanged.

`logout()` clears the credentials and turns automatic login off until the next successful `login()`. After that login, automatic login is on again if the client was created with credentials.

After a remembered error, correct the password or approve the device, then call `login()` or create a new `Client`.

With the official app open, a login is refused.

Details are in [errors](errors.md).

## Refresh without the password

Both tokens expire. The access token is accepted for about 15 days and the refresh token for about 60 days. The server sets both periods and can change them.

`refresh_session()` sends the stored refresh token and saves the new access token and refresh token. The device id and `whoosh_id` stay. It does not need `username` and `password`.

```python
from pathlib import Path

from mywhoosh_api_client import AuthenticationError, Client, FileSessionStore

store = FileSessionStore(Path.home() / ".config" / "my-app" / "mywhoosh-session")
with Client(session_store=store, device_name="my-app") as client:
    try:
        client.refresh_session()
    except AuthenticationError:
        raise SystemExit("Log in again with the email and password.") from None
```

The client never refreshes on its own: a rejected access token still leads to the automatic login or to `AuthenticationError`. Call `refresh_session()` on a schedule, before the access token expires.

A failed refresh leaves the stored session unchanged, so the current access token keeps working until it expires. After `TransportError` call the method again. After `AuthenticationError` log in again.

A session saved before the library kept the refresh token has none. `refresh_session()` then raises `AuthenticationError` without a request until the next login.

## Logout

`logout()` only clears the local session. The device id stays. To revoke access, remove the device in the MyWhoosh app.

## Device name and User-Agent

A published application should set `device_name` to its own name. Otherwise the confirmation email and the device list show the library name.

A published application should set `user_agent_prefix` to its name, version and contact address. Without that prefix the service owner sees only the library link.

The prefix looks like `my-app/1.0` or `my-app/1.0 (+https://example.com/contact)`. Do not put user personal data in this header.

A `User-Agent` set on an injected `http_client` is replaced by the library header. The library header is `mywhoosh-api-client/<version> (+https://github.com/abordage/mywhoosh-api-client)`.

Default values are in [configuration](configuration.md).
