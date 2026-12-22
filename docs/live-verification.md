# Live verification

Checks below used one account. A single check is not a guarantee.

## Checked

- A live login succeeded after the device was approved by email.
- A later login with the saved device id succeeded without another
  confirmation email.
- A live list read returned activity identifiers, titles, types, start times,
  distance and duration.
- Distance is kilometres, checked against the official app on one activity on
  2026-12-22.
- Duration is the value reported by the server and may differ from the
  duration shown in the app.
- A live download of one activity returned a FIT file.
- A live read of every page used the server page counters. The server chose
  the page size and ignored `limit`. On 2026-12-22 the server returned the
  same records for `limit` 3, 10, 20 and 100.
- A live profile read on 2026-12-22 confirmed the path, the read action and
  the field units that `get_profile` returns.
- Lifetime distance in kilometres was confirmed by comparing profile speed
  with the activity list.
- Gender code 0 was confirmed as male on one live account on 2026-12-22.
  Code 1 as female comes from published registration notes.
- A token issued on 2026-12-22 contained an expiry 15 days later. That
  lifetime may change, and the application must handle HTTP 401 at any time.
- On 2026-12-22 a login was refused while the official app was open in the
  menu. The client raised `SessionBusyError`, and the app stayed in the menu.
- A stored token still worked after the app was opened.
- In one check, a login succeeded about a minute after the app was closed.
  The exact wait was not measured.
- On 2026-12-22 an invalid token returned HTTP 426 for a profile read.
- A live write on 2026-12-22 applied FTP, height and weight and restored the
  original values. `VerifiedWeight` and `VerifiedHeight` did not follow those
  writes. The live `PUT` response had no JSON body.
- A live check of `update_profile()` on 2026-12-22 skipped the write for
  unchanged values, changed the three fields with one `PUT`, left every other
  profile field equal, and restored the original values with a second `PUT`.

## Not checked

- Other account methods are not implemented yet.
- How many sessions an account allows is not verified.
- A login during a ride or from another device is not verified.
- A server logout path is not called until a live check finds one.
- Gender code 1 was not confirmed on a live account of this library.
