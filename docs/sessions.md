# Sessions and devices

## Password

The caller passes the password to `login`. The library does not search the
environment or the keychain for it.

The application may read the email and password from the environment and pass
them to `login`. Environment variables are visible to other processes of the
same user. A service should read a `0600` file or systemd credentials instead.

```python
import os

client.login(os.environ["MYWHOOSH_USERNAME"], os.environ["MYWHOOSH_PASSWORD"])
```

## Platform and device name

`platform` defaults to `Android`. `device_name` defaults to
`mywhoosh-api-client`.

The login is visible in the confirmation email and the device list as
`mywhoosh-api-client` with Platform Android. This client is not the Android
app. MyWhoosh sees the login as Platform Android.

A published application should set `device_name` to its own name. Otherwise the
confirmation email and the device list show `mywhoosh-api-client`, and the user
may not recognise the login. The default stays `mywhoosh-api-client`.

## User-Agent

An application that is published should set `user_agent_prefix` to its name,
version and contact address. Without that prefix the service owner sees only
the library link.

The prefix looks like `my-app/1.0` or
`my-app/1.0 (+https://example.com/contact)`. Do not put user personal data in
this header.

A `User-Agent` set on an injected `http_client` is replaced by the library
header. The library header is
`mywhoosh-api-client/<version> (+https://github.com/abordage/mywhoosh-api-client)`.

## Session store

Store the session under the application's own path, for example
`~/.config/my-app/mywhoosh-session`. Copying one example path into two
applications would share one file, one device id and one token.

A new device id is saved before the login request. The first login requires
email confirmation of that device. After approval, log in again with the same
session store.

Keep that session and do not log in before every request. A later login with
the saved device id succeeded without another confirmation email.

An account allows at most 5 devices. Without a persistent `SessionStore` each
run is a new device and a new confirmation email. The default store keeps the
device id only in memory.

The session file holds a format version, the device id, the access token and
`whoosh_id`. An older file without `whoosh_id` still loads.

`download_fit`, `get_profile` and `update_profile` need `whoosh_id`. A custom
`SessionStore` must save that field. If it is missing, log in again with a
store that keeps `whoosh_id`.

On POSIX the session file is written with mode `0600`, and a file that is
readable by group or others is refused. On Windows those mode bits are not
available: the file is protected by the permissions of the user profile.

Do not commit the session file.

## Token

`has_access_token` reports whether a token is stored. It does not check expiry
or revocation. The application must still handle `AuthenticationError` on a
later request.

The token contains account and device identifiers. Keep the file as carefully
as a password: after the device is approved, the password and this device id
can log in without another email.

To remove the device, unlink it in the MyWhoosh app under Logged-in devices,
then delete the file.

Passwords, tokens, device ids, `whoosh_id` and the file address are not written
to logs or to `repr`.

## Login result

`login` returns `LoginResult` with `whoosh_id`. The access token is stored in
the session store and is not a field of that result.

A response that is not JSON, is not an object, or does not match the login
model raises `ResponseError`.

`DeviceTrustError` means the device must be approved by email. It is a subclass
of `AuthenticationError`. `SessionBusyError` means the account already has an
open session. It is a subclass of `AuthenticationError`. Any other explicit
login refusal or a rejected token raises `AuthenticationError`.

## Logout

Call `client.logout()` only to remove the saved token and `whoosh_id`.

`logout` clears the stored token and `whoosh_id` and keeps the device id. The
token is removed only from the local session store. A server logout path is
not called until a live check finds one.

## Re-login

On HTTP 401 the client does not log in again unless `reauth_on_401=True`. The
default is off.

With the official app open, a re-login is refused. A missing `whoosh_id` does
not trigger that re-login.

`get_profile` and `update_profile` also treat HTTP 426 as a rejected token.
Other methods do not.

## Official app

Log in once with the official app closed and keep the session. Close the app
before logging in with this client.

Live checks of the official app are listed in
[live verification](https://github.com/abordage/mywhoosh-api-client/blob/main/docs/live-verification.md).
