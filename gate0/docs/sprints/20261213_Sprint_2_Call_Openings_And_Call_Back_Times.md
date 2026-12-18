# Call openings and call-back times

**Sprint 2 · 13 Dec 2026 · Harshith · Status: merged into `main`**

## What changed
- **Our calls open with who is calling and for whom.** They no longer use the greeting meant for incoming calls.
  (Advisory agent version 27.)
- **Call-back times are understood correctly.** "Call me at 8:12" said in the evening means 20:12. A time that has
  already passed means the next morning at 08:00, never midnight. Exact minutes are kept (agent version 28).
- **An agreed call-back time comes first.** If the farmer has no products yet and says "call me at 8:27", we call at
  8:27, even if he also mentioned a day.
- An approved advisory always waits for the FPO first.
- Short calls keep their transcript in Call Logs.
- **Call Logs opens on today's calls.** Yesterday, a date or All Dates shows the others.

## How to check
In Call Logs, a visit call's transcript starts with our opening. Ask for a call back at a time in a test chat and see
the planned time in the call's details.

## For developers
`gate0/backend/weathercall/visits.py`, `adapters/dialers.py`, tests `test_call_back_and_window.py`,
`test_identity_check.py`; Call Logs in `gate0/frontend/src/components/CallHistoryTable.jsx`.
