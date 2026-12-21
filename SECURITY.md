# Security

Report a vulnerability by email to <box@abordage.dev>, not in an issue.

What counts here:

- a password or token written to a log, an exception message, or `repr`;
- a token file created with permissions wider than `0600` on POSIX;
- a way for the library to read a password that the caller did not pass in.

Do not attach a real password, token, email address, or account export to a
report. Describe the call and the leaked field instead.
