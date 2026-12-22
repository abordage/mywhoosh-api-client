# mywhoosh-api-client

[![CI](https://github.com/abordage/mywhoosh-api-client/actions/workflows/ci.yml/badge.svg)](https://github.com/abordage/mywhoosh-api-client/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/mywhoosh-api-client)](https://pypi.org/project/mywhoosh-api-client/)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/github/license/abordage/mywhoosh-api-client)](https://github.com/abordage/mywhoosh-api-client/blob/main/LICENSE)

Unofficial Python client for a MyWhoosh account.

Not affiliated with MyWhoosh.

The MyWhoosh terms do not grant a public API and do not name unofficial clients.
Using this library can put the account at risk, and MyWhoosh can ask for the
repository to be taken down. Call it only for your own account, and only when
you choose to run a command.

## Installation

Python 3.11 or newer.

```bash
pip install mywhoosh-api-client
```

## Quick start

The first login is confirmed by email. Close the official MyWhoosh app before
logging in with this client.

The caller passes the password. The library does not search the environment or
the keychain for it.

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
    except SessionBusyError:
        raise SystemExit(
            "Close the official app, wait about a minute, then run this example again."
        ) from None
    except DeviceTrustError:
        raise SystemExit(
            "Approve the device from the MyWhoosh email, then run this example again."
        ) from None
    for activity in page.activities:
        print(activity.id, activity.title, activity.distance_km, activity.duration)
```

## Methods

| Method | Does | Changes account data | Details |
| --- | --- | --- | --- |
| `login` | Logs in and stores the token | Registers this device on the first login | [Sessions](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/sessions.md) |
| `logout` | Clears the stored token and `whoosh_id` | No server logout | [Sessions](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/sessions.md) |
| `has_access_token` | Reports whether a token is stored | No | [Sessions](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/sessions.md) |
| `list_activities` | Returns one page of activities | No | [Activities](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/activities.md) |
| `iter_activities` | Yields every activity | No | [Activities](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/activities.md) |
| `download_fit` | Returns the original FIT bytes | No | [Activities](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/activities.md) |
| `get_profile` | Returns the account profile | No | [Profile](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/profile.md) |
| `update_profile` | Writes FTP, weight or height | Yes | [Profile](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/profile.md) |

## Reference

- [Sessions and devices](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/sessions.md)
- [Activities and FIT](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/activities.md)
- [Profile](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/profile.md)
- [Errors and retries](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/errors.md)
- [Live verification](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/live-verification.md)
- [Security](https://github.com/abordage/mywhoosh-api-client/blob/main/SECURITY.md)
- [Contributing](https://github.com/abordage/mywhoosh-api-client/blob/main/CONTRIBUTING.md)
- [Changelog](https://github.com/abordage/mywhoosh-api-client/blob/main/CHANGELOG.md)
- [License](https://github.com/abordage/mywhoosh-api-client/blob/main/LICENSE)

## Credits

- [Pavel Bychko](https://github.com/abordage)
- [All Contributors](https://github.com/abordage/mywhoosh-api-client/graphs/contributors)

## License

The MIT License (MIT). Please see [License File](https://github.com/abordage/mywhoosh-api-client/blob/main/LICENSE) for more information.
