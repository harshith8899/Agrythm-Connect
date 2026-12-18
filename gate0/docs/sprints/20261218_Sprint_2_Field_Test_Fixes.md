# Fixes from the real call test

**Sprint 2 · 18 Dec 2026 · Harshith · Status: merged into `main` on 18 Dec 2026**

We rang our own team's phones on 18 Dec. These things were wrong and are fixed.

## Calls
- Two calls ring at a time. Six at once did not work. The line's real limit is still to be confirmed by Sarvam or Vobiz.
- The call tells what was seen and what to do, for every plot. Before, some advice was skipped.
- A call-back time like "tomorrow 3 PM" is kept. Before, it became 8 AM.
- A retry after a restart still covers all the farmer's plots.
- Today's weather goes with every call, so the agent answers a weather question at once. It knows only today's weather.
- The agent never says an amount, a spray time or a step that is not in the approved advice, even if the farmer asks or guesses (agent version 34).
- A short internet drop no longer loses a call. If the call never went out, it is tried again after 5 minutes and does not use up a try. If it is not clear whether it went out, the farmer is not rung again at once.

## Agrythm Connect dashboard
- One call is one line in Call Logs.
- The visit call is now named **Observation call**. Both together: **Observation + Advisory call**.
- The list says why a call failed: no answer, line busy, or picked up but ended early.
- The second plot also shows the conversation.
- **Edit** opens that farmer's form in Mock Trust AI.
- One failed refresh no longer empties the page or closes a form.
- **Mock Trust AI** opens in a new tab. One sign-in works for both, in every tab. Signing out in one signs out in all.

## Mock Trust AI
- **Edit farmer** stays open until you save or cancel. It also has the mobile number.
- **Needs follow-up** shows only what a person must do. Old cases of earlier farmers are gone, and good calls are no longer sent there.
- **Calls today** counts real calls.

## Phone numbers
- Both dashboards show the whole number, so a wrong one is seen.
- Only people who are signed in see it. Anyone else gets a hidden number.

## Still open
- Product advice with the FPO line works in a chat test, but is not yet confirmed on a real call.
- The live site must use agent version 34 (`SARVAM_VISIT_APP_VERSION` on Render) when this goes live.
- The limit on calls at the same time.

## For developers
`gate0/backend/weathercall/visits.py`, `server.py`, `service.py`, `gate0/backend/trust_ai_demo/mock_trust_ai.py`,
`gate0/frontend/public/mock-trust-ai.html`, `panels.js`. Tests: `test_evening_call.py`, `test_call_log_rows.py`, `test_auth.py`.
