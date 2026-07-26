# Submission comment template

**Inbox2Interview** turns long campus-placement emails into verified Telegram actions.
Students forward a notice to its Caspian email identity; the same agent extracts
source-grounded requirements, checks them deterministically against the student's
profile, and follows up with confirmation buttons and deadline reminders on Telegram.

- **Public repository:** `https://github.com/17AnuragMishra/inbox2interview`
- **Talk to the agent:** Telegram `@inbox2interviewbot`, or forward a notice to
  `inbox2interview@agents.trycaspianai.com`
- **Channels:** Caspian email + Telegram through one `on_message` handler
- **Problem:** students miss short placement deadlines inside noisy, inconsistent notices
- **Code quality:** strict extraction schema, deterministic eligibility, bounded PDFs,
  hashed linking codes, atomic retryable delivery, CI, and no committed secrets
- **Usage:** live email-to-Telegram acceptance flow verified; anonymized pilot counts
  are generated with `inbox2interview-usage`
- **Caspian fit:** email is the evidence channel; Telegram is the action channel;
  proactive `send_message`, normalized threading, and rich callback blocks connect them
