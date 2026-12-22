# Sessions and devices

## First login

Close the official MyWhoosh app before logging in with this client. Log in once and keep the session.

On the first login, `login()` raises `DeviceTrustError`. Approve the device from the MyWhoosh email, then log in again with the same session store.

Keep that session. A saved device id does not need another confirmation email.

## Login recipe

```python
from pathlib import Path

from mywhoosh_api_client import (
    AuthenticationError,
    Client,
    DeviceTrustError,
    FileSessionStore,
    SessionBusyError,
)

store = FileSessionStore(Path.home() / ".config" / "my-app" / "mywhoosh-session")
with Client(session_store=store, device_name="my-app") as client:
    try:
        if not client.has_access_token():
            client.login("rider@example.com", "password-from-the-caller")
        try:
            page = client.list_activities()
        except AuthenticationError:
            client.login("rider@example.com", "password-from-the-caller")
            page = client.list_activities()
    except DeviceTrustError:
        raise SystemExit("Approve the device from the MyWhoosh email, then run again.") from None
    except SessionBusyError:
        raise SystemExit("Close the official app, wait, then run again.") from None
    for activity in page.activities:
        print(activity.id, activity.title, activity.distance_km, activity.duration)
```

## Password

Pass the email and password to `login`. The library never reads them from anywhere else.

A published application must not collect other people's MyWhoosh passwords.

The application may read the email and password from the environment and pass them to `login`. Environment variables are visible to other processes of the same user. A service should read a `0600` file or systemd credentials instead.

```python
import os

client.login(os.environ["MYWHOOSH_USERNAME"], os.environ["MYWHOOSH_PASSWORD"])
```

## Session store

Store the session under the application's own path, for example `~/.config/my-app/mywhoosh-session`. Two applications that share one path share one device id and one token.

A new device id is saved before the login request. After the device is approved, log in again with the same store.

An account allows at most 5 devices. Without a persistent `SessionStore` each run is a new device and a new confirmation email. The default store keeps the device id only in memory.

The session holds the device id, the access token and `whoosh_id`.

`download_fit`, `get_profile` and `update_profile` need `whoosh_id`. A custom `SessionStore` must save that field. If it is missing, log in again with a store that keeps `whoosh_id`. A missing token or `whoosh_id` raises `AuthenticationError`.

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

Keep `device_id`, `access_token` and `whoosh_id`. A store that drops `whoosh_id` cannot download a FIT file or read the profile.

## Token and re-login

`has_access_token` reports whether a token is stored. It does not check expiry or revocation. Handle `AuthenticationError` on a later request.

A rejected token raises `AuthenticationError`. The client does not log in again unless `reauth_on_401=True`. The default is off.

`reauth_on_401` works only after `login()` in the same process. A saved session alone does not give the client a password to log in again.

With the official app open, a re-login is refused.

Details are in [errors](errors.md).

## Logout

`logout()` only clears the local session. The device id stays. To revoke access, remove the device in the MyWhoosh app.

## Device name and User-Agent

A published application should set `device_name` to its own name. Otherwise the confirmation email and the device list show the library name.

A published application should set `user_agent_prefix` to its name, version and contact address. Without that prefix the service owner sees only the library link.

The prefix looks like `my-app/1.0` or `my-app/1.0 (+https://example.com/contact)`. Do not put user personal data in this header.

A `User-Agent` set on an injected `http_client` is replaced by the library header. The library header is `mywhoosh-api-client/<version> (+https://github.com/abordage/mywhoosh-api-client)`.

Default values are in [configuration](configuration.md).
