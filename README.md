# mywhoosh-api-client

[![CI](https://github.com/abordage/mywhoosh-api-client/actions/workflows/ci.yml/badge.svg)](https://github.com/abordage/mywhoosh-api-client/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/mywhoosh-api-client)](https://pypi.org/project/mywhoosh-api-client/)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/github/license/abordage/mywhoosh-api-client)](https://github.com/abordage/mywhoosh-api-client/blob/main/LICENSE)
[![OpenSSF Best Practices](https://img.shields.io/cii/summary/18797?label=OpenSSF)](https://www.bestpractices.dev/projects/18797)

Python client for a MyWhoosh account: activities, FIT files, profile, calendar, favorite workouts, the workout catalog, custom workouts and ZWO files.

This is an unofficial client. It is not affiliated with or endorsed by MyWhoosh, and MyWhoosh does not offer a public API, so it can stop working at any time.

The [MyWhoosh terms](https://mywhoosh.com/terms-and-conditions/) prohibit extracting data with robots, and a breach can lead to suspension of the account. Read the terms and decide for yourself. Use the library only with your own account.

Tested by the maintainer against the live service.

Until 1.0, a minor version can contain incompatible changes. Read the changelog before upgrading.

## Installation

Python 3.11 or newer.

```bash
pip install mywhoosh-api-client
```

## Quick start

Close the official MyWhoosh app before the first request. Pass the email and password to `Client`. The library never reads them from anywhere else.

On the first run the client raises `DeviceTrustError`. Approve the device from the MyWhoosh email, then run the program again with the same session store.

```python
import os
from pathlib import Path

from mywhoosh_api_client import Client, FileSessionStore

store = FileSessionStore(Path.home() / ".config" / "my-app" / "mywhoosh-session")
with Client(
    session_store=store,
    device_name="my-app",
    username=os.environ["MYWHOOSH_USERNAME"],
    password=os.environ["MYWHOOSH_PASSWORD"],
) as client:
    for activity in client.iter_activities():
        print(activity.id, activity.title, activity.distance_km, activity.duration)
```

A complete login recipe is in [Sessions and devices](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/sessions.md).

Create a workout and place it on a day, inside the same `with` block:

```python
from datetime import UTC, datetime, timedelta

from mywhoosh_api_client import WorkoutStep

created = client.create_custom_workout(
    title="Endurance",
    steps=[WorkoutStep.steady(timedelta(minutes=45), power=0.7)],
)
client.schedule_workout(created, datetime(2026, 12, 24, tzinfo=UTC))
```

## Methods

### Session

| Method | Does | Changes account data |
| --- | --- | --- |
| `login` | Logs in and stores the tokens | Registers this device on the first login |
| `refresh_session` | Replaces the stored tokens without the password | No |
| `logout` | Clears the stored tokens and `whoosh_id` in the local session only | No |
| `has_access_token` | Reports whether a token is stored | No |

### Activities

| Method | Does | Changes account data |
| --- | --- | --- |
| `list_activities` | Returns one page of activities | No |
| `iter_activities` | Yields activities, optionally from a start time | No |
| `download_fit` | Returns the original FIT bytes | No |
| `get_activity_summary` | Returns the server summary of one activity | No |

### Profile

| Method | Does | Changes account data |
| --- | --- | --- |
| `get_profile` | Returns the account profile | No |
| `update_profile` | Writes FTP, weight or height | Yes |

### Calendar

| Method | Does | Changes account data |
| --- | --- | --- |
| `list_calendar` | Returns calendar entries in a period | No |
| `schedule_workout` | Places one workout on the calendar | Yes |
| `delete_calendar_entry` | Deletes one calendar entry | Yes |

### Workouts

| Method | Does | Changes account data |
| --- | --- | --- |
| `list_favorite_workouts` | Returns favorite workouts | No |
| `add_favorite_workout` | Adds one workout to favorites | Yes |
| `remove_favorite_workout` | Removes one workout from favorites | Yes |
| `list_workouts` | Returns the ready-made workout catalog | No |
| `get_free_workout_slots` | Returns the number of free custom workout slots | No |
| `list_custom_workouts` | Returns custom workouts | No |
| `create_custom_workout` | Creates one custom workout | Yes |
| `update_custom_workout` | Changes one custom workout | Yes |
| `delete_custom_workout` | Deletes one custom workout | Yes |

### Catalogs

| Method | Does | Changes account data |
| --- | --- | --- |
| `list_routes` | Returns the free-ride route catalog, including climbs and sprints | No |
| `list_achievements` | Returns achievements with the account progress | No |

### Functions

| Function | Does |
| --- | --- |
| `parse_zwo` | Reads a ZWO file |
| `format_zwo` | Writes a ZWO file |

## Reference

- [Sessions and devices](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/sessions.md)
- [Configuration](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/configuration.md)
- [Activities and FIT](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/activities.md)
- [Profile](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/profile.md)
- [Calendar](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/calendar.md)
- [Workouts](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/workouts.md)
- [ZWO files](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/zwo.md)
- [Routes](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/routes.md)
- [Achievements](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/achievements.md)
- [Errors and retries](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/errors.md)
- [Cache](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/cache.md)
- [Models](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/models.md)
- [Testing without the network](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/testing.md)

## Credits

- [Pavel Bychko](https://github.com/abordage)
- [All Contributors](https://github.com/abordage/mywhoosh-api-client/graphs/contributors)

## License

The MIT License (MIT). Please see [License File](https://github.com/abordage/mywhoosh-api-client/blob/main/LICENSE) for more information.
