# Observation calls told point by point

**Sprint 2 · 20 Dec 2026 · Asked by the user and the agronomist · Status: built and tested, not on real calls yet**

## What it is
The agronomist writes what he saw in any way he likes. The farmer hears it as clear points: "I have three quick points ...
First ... Second ... Third ...", then who to contact, then a goodbye (good night after 7 PM).
- Good news first. Each point says what was seen and the one thing to do.
- Nothing is added: no number, product or disease that is not in his notes, and no amount without approved advice.
- Kannada and Telugu use the words from the agronomist's own scripts of 19 Dec.
- The script is written just before the call (about 8 seconds) and shown in the call's details on the dashboard.
- If it cannot be written, the call goes on as before.

## How to check
Call Logs, open an observation call: "Script read to the farmer", in English and in the farmer's language.

## Still open
- Switching it on for real calls (needs the user's yes).
- Advisory, weather and consultation calls in the same shape.
- A native speaker reads the fixed sentences. Hindi has no script from the agronomist yet.

## For developers
`weathercall/call_script.py`, `visits.py` (`_script_variables`), `CallPacketPanel.jsx`, tests `test_call_script.py`,
setting `SARVAM_CALL_SCRIPT`, agent draft in `SARVAM_VISIT_AGENT.md`.
