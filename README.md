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
Login and logout paths are preliminary until a live check.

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

from mywhoosh_api_client import Client, FileTokenStore

store = FileTokenStore(Path.home() / ".config" / "mywhoosh-api-client" / "token")
with Client(token_store=store) as client:
    result = client.login("rider@example.com", "password-from-the-caller")
    print(result.whoosh_id)
    client.logout()
```

The application may read the email and password from the environment and pass
them to `login`. Environment variables are visible to other processes of the
same user. A service should read a `0600` file or systemd credentials instead.

```python
import os

client.login(os.environ["MYWHOOSH_USERNAME"], os.environ["MYWHOOSH_PASSWORD"])
```

On POSIX the token file is written with mode `0600`, and a file that is readable
by group or others is refused. On Windows those mode bits are not available: the
file is protected by the permissions of the user profile.

`login` returns `LoginResult` with `whoosh_id`. The access token is stored in
the token store and is not a field of that result. A response that is not JSON,
is not an object, or does not match the login model raises `ResponseError`.
`AuthenticationError` is only an explicit login refusal or a rejected token.

`logout` clears the stored token. A server logout path is not called until a
live check finds one.

Do not commit the token file. Passwords and tokens are not written to logs or
to `repr`. On HTTP 401 the client does not log in again unless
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
