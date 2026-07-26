# Inbox2Interview

[![CI](https://github.com/17AnuragMishra/inbox2interview/actions/workflows/ci.yml/badge.svg)](https://github.com/17AnuragMishra/inbox2interview/actions/workflows/ci.yml)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**Placement notices arrive by email. Deadlines should reach you where you act.**

Inbox2Interview is a multi-user AI agent for students who miss campus-placement
opportunities inside long emails and PDF circulars. Forward a notice to its Caspian
email address; the same agent extracts the evidence, checks the listed rules against
your profile, and sends a reviewable action card plus deadline reminders on Telegram.

This is deliberately not a general career chatbot. It has one job: turn a placement
notice into a verified, personalized action before the deadline passes.

## Try it

The live channel identities are:

- **Telegram:** [`@inbox2interviewbot`](https://t.me/inbox2interviewbot)
- **Email:** `inbox2interview@agents.trycaspianai.com`

Start on Telegram, add your profile, and forward the first notice with the generated
link code in its email subject. Reviewers can also run the deterministic network-free
demo:

```bash
uv run --extra dev inbox2interview-demo
```

The demo performs this sequence:

1. A student sends `/start` on Telegram and receives a single-use linking code.
2. The student forwards a sample notice to email with the code in the subject.
3. The agent extracts the notice and sends a Telegram action card.
4. The student taps **Track**.
5. A proactive Telegram reminder and an email digest are delivered.

## Why Caspian is core

Email and Telegram are not duplicate frontends:

- **Email is the evidence channel.** It carries long notices, HTML, and PDFs.
- **Telegram is the action channel.** It carries confirmations, status buttons, and
  urgent reminders.
- **One `on_message` handler receives both.** Caspian normalizes sender, conversation,
  threading, media, and replies.
- **`send_message` crosses the channel boundary.** An inbound email becomes a proactive
  Telegram card; scheduled summaries return to the established email conversation.
- **Provider-neutral blocks stay provider-neutral.** The agent sends one card/button
  structure and Caspian renders it for the destination.

```mermaid
flowchart LR
    E[Forwarded email or PDF] --> C[Caspian]
    T[Telegram command] --> C
    C --> H[One message handler]
    H --> X[Grounded extraction]
    X --> R[Deterministic eligibility rules]
    R --> DB[(Student + notice state)]
    DB --> C
    C --> A[Telegram action card]
    C --> D[Monday email digest]
```

The production wiring is in
[`src/inbox2interview/main.py`](src/inbox2interview/main.py); product behavior is
centralized in [`service.py`](src/inbox2interview/service.py).

## Setup

Requirements: Python 3.12+, a Caspian API key, a Telegram bot token from BotFather,
and an OpenAI-compatible model endpoint. Production uses PostgreSQL; SQLite is
supported for a direct local run.

```bash
git clone https://github.com/17AnuragMishra/inbox2interview.git
cd inbox2interview
cp .env.example .env
uv sync --extra dev
uv run inbox2interview
```

Without `uv`, use `python -m pip install -e ".[dev]"` and run `inbox2interview`.

Configure `.env`:

| Variable | Purpose |
| --- | --- |
| `CASPIAN_API_KEY` | Caspian project key |
| `CASPIAN_BASE_URL` | Hosted or self-hosted Caspian gateway |
| `TELEGRAM_BOT_TOKEN` | Token for the agent's Telegram identity |
| `CASPIAN_EMAIL_USERNAME` | Requested agent email username |
| `DATABASE_URL` | SQLite locally or PostgreSQL in deployment |
| `LLM_BASE_URL` | OpenAI-compatible `/v1` base URL |
| `LLM_API_KEY` | Extraction-model credential |
| `LLM_MODEL` | Model name |
| `APP_TIMEZONE` | Default IANA timezone, initially `Asia/Kolkata` |
| `REMINDER_POLL_SECONDS` | Delivery-worker interval |
| `LOG_LEVEL` | Standard Python log level |

`connect_email()` and `connect_telegram()` are idempotent, so restarting the worker
reuses the same Caspian identities.

### PostgreSQL

Any SQLAlchemy PostgreSQL URL is accepted. `postgres://` and `postgresql://` are
normalized to the Psycopg 3 driver automatically.

```bash
docker compose up --build
```

The container is a long-running worker; it does not need an inbound public web port
because Caspian owns channel webhooks and the SDK listens to normalized events.

## Production deployment

The checked-in [`railway.json`](railway.json) builds the Dockerfile as one continuously
running worker. It deliberately disables deployment overlap: two simultaneous Caspian
listeners could process the same channel events.

1. Create a Railway service from this GitHub repository.
2. Add the variables from `.env.example` in Railway's Variables tab.
3. Set `DATABASE_URL` to a TLS-enabled pooled Neon PostgreSQL connection string.
4. Use a fixed structured-output model such as `openai/gpt-4.1-mini` through
   `https://openrouter.ai/api/v1`; `openrouter/free` is useful for demos but its
   availability is variable.
5. Keep exactly one service replica. No public domain or inbound port is required.
6. Deploy and confirm the logs contain `Inbox2Interview is live`, the Caspian email,
   and Telegram handle.

Secrets are runtime variables and are never referenced by the Dockerfile, committed,
or included in the image. Neon is the source of durable state; redeploying the worker
does not lose linked identities, notice status, or reminder delivery state.

## Student workflow

### 1. Link Telegram and email

Send `/start` to the Telegram bot. It responds with an eight-character code that
expires after 15 minutes and is stored only as a SHA-256 hash.

Forward the first placement notice from your own email with this subject:

```text
[LINK ABCD2345] Company placement notice
```

The email sender and Telegram conversation are then attached to one internal user.
Codes are single-use. Entering an email address in Telegram is intentionally not
enough to claim that identity.

### 2. Add a profile

```text
/profile branch=CSE cgpa=8.2 year=2027 backlogs=0
```

The model extracts requirements, but ordinary code performs every comparison.
The UI says “matches known rules,” never “guaranteed eligible.”

### 3. Review and act

Each notice receives **Track**, **Applied**, **Skip**, and **Correct details** actions.
Ambiguous or low-confidence deadlines also require **Confirm deadline**. No reminders
are scheduled until the deadline is confirmed and the notice is tracked.

Default delivery:

- Telegram reminder approximately 24 hours before the deadline.
- Telegram reminder approximately 3 hours before the deadline.
- Immediate Telegram warning when fewer than 24 hours remain.
- Monday morning email digest in the student's timezone.

## Commands

| Command | Behavior |
| --- | --- |
| `/start` | Create or rotate a linking code |
| `/profile ...` | Show or update the placement profile |
| `/list` | Show active notices |
| `/digest` | Send the current digest to linked email |
| `/timezone Asia/Kolkata` | Change deadline and digest timezone |
| `/unlink email\|telegram` | Remove a channel identity |
| `/delete_me CONFIRM` | Permanently delete the user's data |
| `/help` | Show command help |

`/correct NOTICE_ID deadline=2026-08-15T18:00:00+05:30` is shown only after the
**Correct details** action.

## Extraction and safety

The model returns a strict `NoticeExtraction` schema containing company, role,
locations, branches, CGPA, backlog policy, graduation years, deadline, URL,
documents, source quotes, missing fields, and confidence.

Safety boundaries:

- The extraction prompt forbids inventing requirements.
- Eligibility is deterministic and independently tested.
- Ambiguous deadlines cannot silently schedule reminders.
- Full email bodies, profile data, credentials, and link codes are never logged.
- Only a bounded source excerpt and structured fields are retained.
- PDFs are limited to 8 MB, 20 pages, HTTPS/public hosts, and 50,000 extracted
  characters.
- Encrypted PDFs, scanned image-only PDFs, local URLs, and redirects are rejected.
- Unsupported attachments such as spreadsheets and inline logos are safely ignored
  when the email still contains readable text/HTML or a supported PDF.
- Notice deduplication is isolated per user.
- Reminder rows are atomically claimed, retried three times, and protected against
  stale worker claims after restarts.

## Tests

```bash
uv run --extra dev pytest
uv run --extra dev ruff check .
uv run --extra dev mypy
```

The suite covers:

- structured extraction and OpenAI-compatible fallback behavior;
- ambiguous dates and timezone normalization;
- CGPA, branch, graduation-year, and backlog boundaries;
- single-use/expired identity codes;
- per-user notice deduplication;
- bounded PDF rejection paths;
- one shared email/Telegram handler;
- rich callback actions;
- immediate, 24-hour, and 3-hour reminders;
- delivery failure, retry, and restart-safe claims.

## Evaluation criteria

### Problem it solves

Campus notices are long, inconsistently formatted, and separated from the channel
where students respond quickly. Inbox2Interview turns each notice into a
source-grounded deadline decision and follows it to completion.

### Code quality

Domain schemas, deterministic rules, persistence, transport handling, rendering, and
delivery are separate modules. Secrets use environment variables; failure modes and
privacy boundaries are explicit; CI runs tests, lint, and type checks.

### Adoption and usage

The repository includes a zero-network demo and a reviewer-ready live flow at
`@inbox2interviewbot` and `inbox2interview@agents.trycaspianai.com`. Anonymized
counts—not student content—report linked users, notices processed, confirmed
deadlines, and status actions. The initial validation target is 3–5 student testers.

Generate that shareable aggregate report with:

```bash
uv run inbox2interview-usage
```

### How Caspian fits

Caspian is the communication layer rather than an add-on: one normalized handler,
email/Telegram identities, message threading, rich interactions, media, and proactive
cross-channel delivery all use the SDK.

## Explicit v1 limits

Inbox2Interview does not scrape jobs, apply on a student's behalf, score resumes,
write calendars, OCR scanned images, guarantee eligibility, or provide general career
coaching.

## License

MIT
