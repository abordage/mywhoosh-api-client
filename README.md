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

This revision contains a synchronous HTTP transport, typed errors and a token
store. HTTP login and account methods are not implemented yet.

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
the keychain for it. A token can be stored with `FileTokenStore`. On POSIX the
file is written with mode `0600`, and a file that is readable by group or others
is refused. On Windows those mode bits are not available: the file is protected
by the permissions of the user profile.

```python
from pathlib import Path

from mywhoosh_api_client import FileTokenStore

store = FileTokenStore(Path.home() / ".config" / "mywhoosh-api-client" / "token")
store.save("token-from-login")
print(store.load())
```

Do not commit the token file. Passwords and tokens are not written to logs or
to `repr`.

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
