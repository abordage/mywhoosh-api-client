# Profile

## Read

`get_profile` returns `Profile`. The session must contain `whoosh_id`. The
request is `POST` with read action 1052.

An invalid token on a profile call returns HTTP 426. Without
`reauth_on_401` the caller sees `APIError` with `status_code` 426, not
`AuthenticationError`. Log in again, or enable `reauth_on_401`. The README
example catches `AuthenticationError` around `list_activities` and does not
catch this 426.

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

`best_power` has nine durations: 5 seconds, 30 seconds, 1, 3, 5, 12, 20, 30
and 60 minutes. `power_passport` has 6 seconds, 30 seconds, 3 minutes and
12 minutes.

`gender` maps code 0 to male and code 1 to female. Any other integer is
`unknown`. An empty name is `None`. Birth date comes from the personal
structure. Missing parts or zeros become `None`. An impossible date raises
`ResponseError`. Personal fields are omitted from `repr`.

`level` and `xp` are the cycling values. Running and rowing have their own
level and XP since
[MyWhoosh 5.8.0](https://mywhoosh.com/mywhoosh-5-8-0-more-ways-to-row-more-ways-to-progress/).

A missing key or `null` is `None`. A wrong type, a boolean, NaN, infinity or a
negative measure raises `ResponseError` with the field name and without the
value.

## Update

`update_profile` writes FTP, weight or height and returns the confirmed
profile. `None` leaves a field unchanged.

```python
profile = client.update_profile(ftp_watts=250, weight_kg=72.5, height_cm=178)
print(profile.ftp_watts, profile.weight_kg, profile.height_cm)
```

Values must be real: FTP and weight affect the race category, and MyWhoosh
rules forbid changing weight or height during a competition.

The server accepts the profile only as a whole. Do not call this during a ride
or while the official app is open: changes made between the read and the write
are lost.

Confirmed weight and height (`VerifiedWeight`, `VerifiedHeight`) are not
changed.

The method reads the raw profile, changes only the given fields, sends one
`PUT` with action 1051 and reads the profile again. If the requested fields
already match, no `PUT` is sent.

The `PUT` is not retried after a timeout, a dropped connection, HTTP 429 or a
5xx response. After a timeout, a dropped connection or a 5xx response the
write outcome is unknown: read the profile again.

An explicit HTTP 401 or 426 on the `PUT` can trigger one new login and one
retry when `reauth_on_401` is on.

If the `PUT` succeeded and the confirming read failed, the method raises
`ResponseError` with `profile update was sent but not confirmed`. If the
confirming read succeeded and a requested field does not match, the method
raises `ResponseError` with `profile update was not confirmed` and the field
name.

Live checks of the profile read and write are listed in
[live verification](live-verification.md).
