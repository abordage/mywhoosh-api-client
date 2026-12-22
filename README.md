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

## Status

This package can log in, log out, list activities, download the original
FIT file of an activity, read the account profile and update FTP, weight
and height. Other account methods are not implemented yet. A live login
succeeded after the device was approved by email. A live list read returned
activity identifiers, titles, types, start times, distance and duration.
Distance is kilometres, checked against the official app on one activity on
2026-12-22. Duration is the value reported by the server and may differ
from the duration shown in the app. A live download of one activity
returned a FIT file. A live read of every page used the server page
counters; the server chose the page size and ignored `limit`. A live profile read on 2026-12-22 confirmed the path,
the read action and the field units that `get_profile` returns. Lifetime
distance in kilometres was confirmed by comparing profile speed with the
activity list. A live write on 2026-12-22 applied FTP, height and weight
and restored the original values.

## Requirements

- Python 3.11 or newer
- [uv](https://docs.astral.sh/uv/) for development

## Installation

```bash
pip install mywhoosh-api-client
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
    SessionBusyError,
)

store = FileSessionStore(Path.home() / ".config" / "my-app" / "mywhoosh-session")
with Client(session_store=store, device_name="my-app") as client:
    try:
        if not client.has_access_token():
            client.login("rider@example.com", "password-from-the-caller")
        try:
            activities = list(client.iter_activities())
        except AuthenticationError:
            client.login("rider@example.com", "password-from-the-caller")
            activities = list(client.iter_activities())
    except SessionBusyError:
        raise SystemExit(
            "Close the official app, wait about a minute, then run this example again."
        ) from None
    except DeviceTrustError:
        raise SystemExit(
            "Approve the device from the MyWhoosh email, then run this example again."
        ) from None
    for activity in activities:
        print(activity.id, activity.title, activity.distance_km, activity.duration)
        if activity.activity_file_id is not None:
            payload = client.download_fit(activity)
            print(len(payload))
```

`has_access_token` reports whether a token is stored. It does not check expiry
or revocation. `list_activities` returns one page, newest first. On 2026-12-22
the server returned the same records for `limit` 3, 10, 20 and 100, so the
server chooses the page size. A page after the last page raises
`ResponseError`, not an empty list. `iter_activities` yields every activity
and requests the next page only when the caller reads further. The whole list
is `list(client.iter_activities())`. Reading stops when the requested page is
greater than or equal to `total_pages`, or when a page is empty. A repeated
`id` is skipped. If an activity is deleted while reading, a record can be
skipped or the next request can raise `ResponseError`. Start the read again
in that case.
`distance_km` is kilometres. `duration` is the value reported by the server
and may differ from the duration shown in the official app.

`download_fit` returns the original FIT bytes of one activity. The activity
must have `activity_file_id`. The session must contain `whoosh_id`. A custom
`SessionStore` must save that field. If it is missing, log in again with a
store that keeps `whoosh_id`. The method asks the API for a new file address
on every call and does not keep that address. The file host does not receive
the access token. Only `https` on port 443 is accepted. The method checks
the FIT header size and the declared length. It does not verify the CRC.
A GPX or XML body raises `ResponseError`. The file size limit is 32 MiB.

`get_profile` returns `Profile`. The session must contain `whoosh_id`. The
request is `POST` with read action 1052.

```python
profile = client.get_profile()
print(profile.ftp_watts, profile.best_power.minutes_20, profile.totals.ride_time)
```

| Field | Unit | Zero |
| --- | --- | --- |
| `weight_kg`, `height_cm`, `ftp_watts` | kg, cm, W | `None` |
| `max_power_watts`, `best_power.*`, `power_passport.*` | W | `None` |
| `max_heart_rate_bpm` | bpm | `None` |
| `totals.distance_km` | km | stays 0 |
| `totals.ride_time` | `timedelta` from server seconds | stays 0 |
| `totals.elevation_m` | m | stays 0 |
| `totals.calories_kcal` | kcal | stays 0 |
| `level`, `xp`, `coins`, `gems` | count | stays 0 |

`gender` maps code 0 to male and code 1 to female. Code 0 was confirmed on
one live account on 2026-12-22. Code 1 comes from published registration
notes. Any other integer is `unknown`. An empty name is `None`. Birth date
comes from the personal structure. Missing parts or zeros become `None`. An
impossible date raises `ResponseError`. Personal fields are omitted from
`repr`. `level` and `xp` are the cycling values. Running and rowing have
their own level and XP since
[MyWhoosh 5.8.0](https://mywhoosh.com/mywhoosh-5-8-0-more-ways-to-row-more-ways-to-progress/).

`update_profile` writes FTP, weight or height and returns the confirmed
profile. `None` leaves a field unchanged. Values must be real: FTP and
weight affect the race category, and MyWhoosh rules forbid changing weight
or height during a competition. The server accepts the profile only as a
whole. Do not call this during a ride or while the official app is open:
changes made between the read and the write are lost. Confirmed weight and
height (`VerifiedWeight`, `VerifiedHeight`) are not changed. After a
timeout, a dropped connection or a 5xx response the write outcome is
unknown: read the profile again. A live write on 2026-12-22 applied FTP,
height and weight and restored the original values.

```python
profile = client.update_profile(ftp_watts=250, weight_kg=72.5, height_cm=178)
print(profile.ftp_watts, profile.weight_kg, profile.height_cm)
```

`httpx` writes the request address at INFO. A signed file address can then
appear in the application log. The library does not change that logger.
To keep the address out of the log:

```python
import logging

logging.getLogger("httpx").setLevel(logging.WARNING)
```

Call `client.logout()` only to remove the saved token and `whoosh_id`.

A new device id is saved before the login request. The first login requires
email confirmation of that device. After approval, log in again with the same
session store. Keep that session and do not log in before every request. A
later login with the saved device id succeeded without another confirmation
email. An account allows at most 5 devices. Without a persistent
`SessionStore` each run is a new device and a new confirmation email. The
default store keeps the device id only in memory.

The session file holds a format version, the device id, the access token
and `whoosh_id`. An older file without `whoosh_id` still loads.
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
of `AuthenticationError`. `SessionBusyError` means the account already has an
open session. It is a subclass of `AuthenticationError`. Any other explicit
login refusal or a rejected token raises `AuthenticationError`.

`logout` clears the stored token and `whoosh_id` and keeps the device id.
The token is removed only from the local session store. A server logout
path is not called until a live check finds one.

Do not commit the session file. Passwords, tokens, device ids, `whoosh_id`
and the file address are not written to logs or to `repr`. On HTTP 401 the
client does not log in again unless `reauth_on_401=True`. The default is
off. With the official app open, a re-login is refused. A missing
`whoosh_id` does not trigger that re-login.

## Sessions and the official app

On 2026-12-22 a login was refused while the official app was open in the menu.
The client raised `SessionBusyError`, and the app stayed in the menu. A stored
token still worked after the app was opened. Log in once with the official app
closed and keep the session. In one check, a login succeeded about a minute
after the app was closed. The exact wait was not measured, and one check is
not a guarantee. How many sessions an account allows is not verified. A login
during a ride or from another device is not verified. Close the app before
logging in with this client.

## Development

```bash
uv sync --locked
uv run ruff format --check
uv run ruff check
uv run mypy
uv run pytest --cov
```

Security reports: [SECURITY.md](https://github.com/abordage/mywhoosh-api-client/blob/main/SECURITY.md).
Release notes: [CHANGELOG.md](https://github.com/abordage/mywhoosh-api-client/blob/main/CHANGELOG.md).

## Contributing

Please see [CONTRIBUTING](https://github.com/abordage/mywhoosh-api-client/blob/main/CONTRIBUTING.md) for details.

## Credits

- [Pavel Bychko](https://github.com/abordage)
- [All Contributors](https://github.com/abordage/mywhoosh-api-client/graphs/contributors)

## License

The MIT License (MIT). Please see [License File](https://github.com/abordage/mywhoosh-api-client/blob/main/LICENSE) for more information.
