# Missed-call message for visit and advisory calls

**Sprint 4 · ACK-112 · 24 Dec 2026 · Status: built and tested with simulated calls, not live**

## What it is
When every try of a visit or advisory call goes unanswered, the farmer gets the information in one message, after "we tried to
call you but could not reach you": what was seen on the visit, or the approved advisory. It does not ask the farmer to ring back
(user, 24 Dec 2026; the ticket had said no advice and ring back). By email now; by WhatsApp or SMS once those are set up.

## Rules
- Only after the last try (no answer or busy), once per call.
- None after a technical failure, for demo farmers, without consent, or when messages are off in Settings.
- A visit with nothing noted sends no message, as after an answered call.
- The call stays Unresolved. Its next step in Call Logs says whether the message was sent, and how.

## Language
Every message to a farmer (weather, visit, advisory, products ready, and these) goes in the farmer's language. Product names,
"Foliar Spray" and all numbers stay as written. If a part cannot be translated, it goes as written and the team gets an alert.
WhatsApp needs each template approved in each language; until then the email goes.

## Still open
- A native speaker reads the Hindi, Kannada and Telugu wording (`message_words.py`).
- WhatsApp: submit `agrythm_visit_missed_call`, `agrythm_advisory_missed_call` and `agrythm_summary_missed_call` to Meta.
  SMS: provider and DLT (ACK-72).

## For developers
`messages.py` (`MISSED_OF`), `visits.py` (`_whatsapp_after`, `_missed_note`), `tests/test_missed_call_message.py`.
