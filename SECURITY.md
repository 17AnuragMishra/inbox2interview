# Security policy

## Reporting

Please do not open a public issue for a vulnerability involving credentials, identity
linking, message privacy, or cross-user data access. Email the repository owner through
the address on their GitHub profile with the subject `Inbox2Interview security report`.

Include the affected flow, reproduction steps, and impact. Do not include real student
placement notices, profile data, API keys, Telegram tokens, or link codes.

## Supported version

The latest commit on `main` is the supported version during the internship challenge.

## Data boundaries

- Secrets are supplied only through environment variables.
- Link codes are short-lived, single-use, and stored as hashes.
- Full message bodies, credentials, profile values, and link codes are excluded from logs.
- A bounded source excerpt and structured notice facts are retained for review and
  deduplication.
- `/delete_me CONFIRM` removes the user's stored identities, profile, notices, events,
  reminders, and digest state.
