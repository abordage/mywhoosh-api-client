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

This revision can log in and log out. Account methods are not implemented yet.
A live login was refused until the device is approved by email. A successful
login is not verified yet.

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
the keychain for it. `platform` is omitted unless the caller sets it. The
default is not `Android`. Passing `platform="Android"` makes the client present
itself as the official Android app.

```python
from pathlib import Path

from mywhoosh_api_client import Client, DeviceTrustError, FileSessionStore

store = FileSessionStore(Path.home() / ".config" / "mywhoosh-api-client" / "session")
with Client(session_store=store) as client:
    try:
        result = client.login("rider@example.com", "password-from-the-caller")
    except DeviceTrustError:
        # Approve the device from the MyWhoosh email, then log in again.
        result = client.login("rider@example.com", "password-from-the-caller")
    print(result.whoosh_id)
    client.logout()
```

A new device id is saved before the login request. MyWhoosh then sends an
email to approve that device. After approval, log in again with the same
session store. Later runs need a persistent `SessionStore`; the default store
keeps the device id only in memory.

The session file holds a format version, the device id and the access token.
Keep it as carefully as a password: after the device is approved, the password
and this device id can log in without another email. To forget the device,
delete the file.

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

`logout` clears the stored token and keeps the device id. A server logout path
is not called until a live check finds one.

Do not commit the session file. Passwords, tokens and device ids are not written
to logs or to `repr`. On HTTP 401 the client does not log in again unless
`reauth_on_401=True`. The default is off.

## One session

A MyWhoosh account allows one session. A login while the official app is open
may be refused, or it may sign the app out. That behaviour is not verified yet.
Close the app before using this client.

## Development

```bash
uv sync --locked
uv run ruff format --check
uv run ruff check
uv run mypy
uv run pytest --cov
```

Commits, pull requests and releases: [CONTRIBUTING.md](CONTRIBUTING.md).
Security reports: [SECURITY.md](SECURITY.md).
Release notes: [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE).
