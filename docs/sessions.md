# Sessions and devices

## Password

The caller passes the password to `login`. The library does not search the environment or the keychain for it.

A published application must not collect other people's MyWhoosh passwords.

The application may read the email and password from the environment and pass them to `login`. Environment variables are visible to other processes of the same user. A service should read a `0600` file or systemd credentials instead.

```python
import os

client.login(os.environ["MYWHOOSH_USERNAME"], os.environ["MYWHOOSH_PASSWORD"])
```

## First login

Close the official MyWhoosh app before logging in with this client.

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
        page = client.list_activities()
    except DeviceTrustError:
        raise SystemExit(
            "Approve the device from the MyWhoosh email, then run this example again."
        ) from None
    except SessionBusyError:
        raise SystemExit("Close the official app, wait, then run this example again.") from None
    except AuthenticationError:
        client.login("rider@example.com", "password-from-the-caller")
        page = client.list_activities()
    for activity in page.activities:
        print(activity.id, activity.title, activity.distance_km, activity.duration)
```

## Platform and device name

`platform` defaults to `Android`. `device_name` defaults to `mywhoosh-api-client`.

A published application should set `device_name` to its own name. Otherwise the confirmation email and the device list show `mywhoosh-api-client`.

## User-Agent

A published application should set `user_agent_prefix` to its name, version and contact address. Without that prefix the service owner sees only the library link.

The prefix looks like `my-app/1.0` or `my-app/1.0 (+https://example.com/contact)`. Do not put user personal data in this header.

A `User-Agent` set on an injected `http_client` is replaced by the library header. The library header is `mywhoosh-api-client/<version> (+https://github.com/abordage/mywhoosh-api-client)`.

## Session store

Store the session under the application's own path, for example `~/.config/my-app/mywhoosh-session`. Two applications that share one path share one device id and one token.

A new device id is saved before the login request. After the device is approved, log in again with the same store.

An account allows at most 5 devices. Without a persistent `SessionStore` each run is a new device and a new confirmation email. The default store keeps the device id only in memory.

The session holds the device id, the access token and `whoosh_id`. An older file without `whoosh_id` still loads.

`download_fit`, `get_profile` and `update_profile` need `whoosh_id`. A custom `SessionStore` must save that field. If it is missing, log in again with a store that keeps `whoosh_id`. A missing token or `whoosh_id` raises `AuthenticationError`.

On POSIX the session file is written with mode `0600`, and a file that is readable by group or others is refused. On Windows those mode bits are not available: the file is protected by the permissions of the user profile.

Treat the session file like a password. Do not commit it.

To remove the device, unlink it in the MyWhoosh app under Logged-in devices, then delete the file.

Passwords, tokens, device ids, `whoosh_id` and the file address are not written to logs or to `repr`.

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

## Token

`has_access_token` reports whether a token is stored. It does not check expiry or revocation. Handle `AuthenticationError` on a later request.

## Login result

`login` returns `LoginResult` with `whoosh_id`. The access token stays in the session store.

A response that is not JSON, is not an object, or does not match the login model raises `ResponseError`. Login refusals are listed in [errors](errors.md).

## Logout

`logout()` only clears the local session. The device id stays. To revoke access, remove the device in the MyWhoosh app.

## Re-login

On HTTP 401 the client does not log in again unless `reauth_on_401=True`. The default is off.

`reauth_on_401` works only after `login()` in the same process. A saved session alone does not give the client a password to log in again.

With the official app open, a re-login is refused. A missing `whoosh_id` does not trigger that re-login.

A rejected token raises `AuthenticationError`. Details are in [errors](errors.md).

## Official app

Log in once with the official app closed and keep the session. Close the app before logging in with this client.
