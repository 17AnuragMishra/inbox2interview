# Network-free demo transcript

Run:

```bash
uv run inbox2interview-demo
```

Expected milestones:

```text
Inbox2Interview — network-free cross-channel demo

REPLY on telegram
Welcome to Inbox2Interview.
Forward a placement email to the agent with [LINK …] in the subject.

REPLY on telegram
Profile saved.

REPLY on email
Email linked. I am now extracting this placement notice.

OUTBOUND → telegram:student
Northstar Labs — Graduate Software Engineer
Eligibility: Matches your known profile

OUTBOUND → telegram:student
Tracking Northstar Labs — Graduate Software Engineer. 2 reminder(s) scheduled.

OUTBOUND → telegram:student
Urgent: deadline in about 3 hours

OUTBOUND → email:placement
Inbox2Interview weekly digest

Demo complete: email evidence → Telegram action → proactive reminder → email digest.
```

The code is randomized and intentionally redacted from this committed transcript.
