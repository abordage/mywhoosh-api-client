# Security

Report a vulnerability with [GitHub private vulnerability reporting](https://github.com/abordage/mywhoosh-api-client/security/advisories/new).
If that form is unavailable, email <box@abordage.dev>. Do not open an issue.

What counts here:

- a password, token or device id written to a log, an exception message, or `repr`;
- a session file created with permissions wider than `0600` on POSIX;
- a way for the library to read a password that the caller did not pass in.

Do not attach a real password, token, device id, email address, or account export
to a report. Describe the call and the leaked field instead.
