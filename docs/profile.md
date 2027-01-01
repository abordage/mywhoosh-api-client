# Profile

## Read

`get_profile` returns `Profile`. The session must contain `whoosh_id`.

A rejected token raises `AuthenticationError`.

```python
profile = client.get_profile()
print(profile.ftp_watts, profile.best_power.minutes_20, profile.totals.ride_time)
```

## Fields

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
| `first_name`, `last_name` | text | |
| `birth_date` | `date` | |
| `gender` | `Gender` | |

`best_power` has `seconds_5`, `seconds_30`, `minutes_1`, `minutes_3`, `minutes_5`, `minutes_12`, `minutes_20`, `minutes_30` and `minutes_60`. `power_passport` has `seconds_6`, `seconds_30`, `minutes_3` and `minutes_12`.

`gender` is `male`, `female` or `unknown`. An empty name is `None`. A missing or incomplete birth date is `None`. An impossible date raises `ResponseError`. Personal fields are omitted from `repr`.

`level` and `xp` are the cycling values. Running and rowing have their own level and XP since [MyWhoosh 5.8.0](https://mywhoosh.com/mywhoosh-5-8-0-more-ways-to-row-more-ways-to-progress/).

A missing value is `None`. An invalid value raises `ResponseError` that names the field and does not include the value.

## Update

`update_profile` writes FTP, weight or height and returns the profile read back from the server. `None` leaves a field unchanged. At least one field is required and each value must be greater than zero, otherwise `ValueError` is raised. Other profile fields stay unchanged.

```python
profile = client.update_profile(ftp_watts=250, weight_kg=72.5, height_cm=178)
print(profile.ftp_watts, profile.weight_kg, profile.height_cm)
```

Values must be real: FTP and weight affect the race category, and MyWhoosh rules forbid changing weight or height during a competition.

Do not call this during a ride or while the official app is open: changes made between the read and the write are lost.

Weight and height verified by MyWhoosh for racing are not affected.

If the requested fields already match, no write is sent.

Write retries and an unknown outcome are described in [Errors and retries](errors.md). After `WriteOutcomeUnknownError`, call `update_profile` again with the same arguments.
