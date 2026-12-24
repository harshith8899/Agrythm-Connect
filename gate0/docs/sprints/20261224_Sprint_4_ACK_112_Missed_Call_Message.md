# Missed-call message for visit and advisory calls

**Sprint 4 · ACK-112 · 24 Dec 2026 · Status: built and tested with simulated calls, not live**

## What it is
When every try of a visit or advisory call goes unanswered, the farmer gets one short message: who called, why, and the number to
ring back. It never holds the advice. By email now; by WhatsApp or SMS once those are set up.

## Rules
- Only after the last try (no answer or busy), once per call. It takes the place of the usual written copy.
- None after a technical failure, for demo farmers, without consent, or when messages are off in Settings.
- A dropped call is not called missed.
- The call stays Unresolved. Its next step in Call Logs says whether the message was sent, and how.
- The number is our own line (`SARVAM_AGENT_PHONE`). Not set: "the number we called from".

## Still open
- English only, like every message now. Other languages need a native speaker.
- WhatsApp: submit `agrythm_visit_missed_call` and `agrythm_advisory_missed_call` to Meta. SMS: provider and DLT (ACK-72).

## For developers
`messages.py` (`KIND_VISIT_MISSED`, `KIND_ADVISORY_MISSED`), `visits.py` (`_whatsapp_after`, `_missed_note`),
`tests/test_missed_call_message.py`.
