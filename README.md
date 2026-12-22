# mywhoosh-api-client

[![CI](https://github.com/abordage/mywhoosh-api-client/actions/workflows/ci.yml/badge.svg)](https://github.com/abordage/mywhoosh-api-client/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/github/license/abordage/mywhoosh-api-client)](LICENSE)

Unofficial Python client for a MyWhoosh account.

Not affiliated with MyWhoosh.

The MyWhoosh terms do not grant a public API and do not name unofficial clients.
Using this library can put the account at risk, and MyWhoosh can ask for the
repository to be taken down. Call it only for your own account, and only when
you choose to run a command.

## Status

This revision can log in, log out and list activities. Other account methods
are not implemented yet. A live login succeeded after the device was approved
by email. A live list read returned activity identifiers, titles, types and
start times.

## Requirements

- Python 3.11 or newer
- [uv](https://docs.astral.sh/uv/) for development

## Installation

The package is not on PyPI yet. From a checkout:

```bash
uv sync --locked
```

## Usage

The caller passes the password. The library does not search the environment or
the keychain for it. `platform` defaults to `Android`. `device_name` defaults
to `mywhoosh-api-client`. The login is visible in the confirmation email and
the device list as `mywhoosh-api-client` with Platform Android. This client is
not the Android app; MyWhoosh sees the login as Platform Android.

An application that is published should set `user_agent_prefix` to its name,
version and contact address. Without that prefix the service owner sees only
the library link. The prefix looks like `my-app/1.0` or
`my-app/1.0 (+https://example.com/contact)`. Do not put user personal data in
this header. A `User-Agent` set on an injected `http_client` is replaced by
the library header.

A published application should set `device_name` to its own name. Otherwise the
confirmation email and the device list show `mywhoosh-api-client`, and the user
may not recognise the login. The default stays `mywhoosh-api-client`. Store the
session under the application's own path, for example
`~/.config/my-app/mywhoosh-session`. Copying one example path into two
applications would share one file, one device id and one token.

```python
from pathlib import Path

from mywhoosh_api_client import (
    AuthenticationError,
    Client,
    DeviceTrustError,
    FileSessionStore,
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
        raise SystemExit(
            "Approve the device from the MyWhoosh email, then run this example again."
        ) from None
    for activity in page.activities:
        print(activity.id, activity.title)
```

`has_access_token` reports whether a token is stored. It does not check expiry
or revocation. `list_activities` returns one page, newest first. The server may
return fewer records than `limit`. To read further pages, keep requesting while
`current_page < total_pages`. If those counters are absent, stop on an empty
page. Do not compare the number of records with `limit`.

Call `client.logout()` only to remove the saved token.

A new device id is saved before the login request. The first login requires
email confirmation of that device. After approval, log in again with the same
session store. Keep that session and do not log in before every request. A
later login with the saved device id succeeded without another confirmation
email. An account allows at most 5 devices. Without a persistent
`SessionStore` each run is a new device and a new confirmation email. The
default store keeps the device id only in memory.

The session file holds a format version, the device id and the access token.
A token issued on 2026-12-22 contained an expiry 15 days later. That lifetime
may change, and the application must handle HTTP 401 at any time. The token
contains account and device identifiers. Keep the file as carefully as a
password: after the device is approved, the password and this device id can
log in without another email. To remove the device, unlink it in the MyWhoosh
app under Logged-in devices, then delete the file.

The application may read the email and password from the environment and pass
them to `login`. Environment variables are visible to other processes of the
same user. A service should read a `0600` file or systemd credentials instead.

```python
import os

client.login(os.environ["MYWHOOSH_USERNAME"], os.environ["MYWHOOSH_PASSWORD"])
```

On POSIX the session file is written with mode `0600`, and a file that is readable
by group or others is refused. On Windows those mode bits are not available: the
file is protected by the permissions of the user profile.

`login` returns `LoginResult` with `whoosh_id`. The access token is stored in
the session store and is not a field of that result. A response that is not JSON,
is not an object, or does not match the login model raises `ResponseError`.
`DeviceTrustError` means the device must be approved by email. It is a subclass
of `AuthenticationError`. Any other explicit login refusal or a rejected token
raises `AuthenticationError`.

`logout` clears the stored token and keeps the device id. The token is removed
only from the local session store. A server logout path is not called until a
live check finds one.

Do not commit the session file. Passwords, tokens and device ids are not written
to logs or to `repr`. On HTTP 401 the client does not log in again unless
`reauth_on_401=True`. The default is off: an automatic login may sign the
official app out, and that behaviour is not verified.

## Sessions and the official app

MyWhoosh may refuse a login while another session is open; the client then
raises `SessionBusyError`. How many sessions an account allows is not verified.
Opening the official app to the main menu did not revoke a stored token.
A login while the official app is open may be refused, or it may sign the app
out. That behaviour is not verified yet. Close the app before logging in with
this client.

## Development

```bash
uv sync --locked
uv run ruff format --check
uv run ruff check
uv run mypy
uv run pytest --cov
```

Security reports: [SECURITY.md](SECURITY.md).
Release notes: [CHANGELOG.md](CHANGELOG.md).

## Contributing

Please see [CONTRIBUTING](CONTRIBUTING.md) for details.

## Credits

- [Pavel Bychko](https://github.com/abordage)
- [All Contributors](https://github.com/abordage/mywhoosh-api-client/graphs/contributors)

## License

The MIT License (MIT). Please see [License File](LICENSE) for more information.
