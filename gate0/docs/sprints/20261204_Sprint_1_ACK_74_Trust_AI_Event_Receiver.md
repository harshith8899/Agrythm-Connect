# ACK-74 · Agrythm Connect receives events from Trust AI and the FPO

**Sprint 1 · 4 Dec 2026 · Harshith · Status: done, pushed to the branch (PR #87), not merged to main**

## In one line
When something happens in Trust AI (a field visit is finished, an advisory is approved), Trust AI sends Agrythm Connect
a short signed message (an "event"), and Agrythm Connect calls the farmer.

## What it does
| Event | Sent when | What Agrythm Connect does |
|---|---|---|
| visit_completed | the agronomist finished a field visit | calls the farmer: "the agronomist visited, the advisory is coming" |
| prescription_approved (also called advisory_approved) | an advisory was approved | calls the farmer and reads out the approved advisory |
| bill_ready | the FPO's bill for the farmer is ready | stores it only: this call is not built yet |
| handover_confirmed | the FPO handed the inputs to the farmer | stores it only: this call is not built yet |

## Safety rules (all tested)
- **Signed:** every event must carry a signature made with a shared secret. An unsigned or wrongly signed event is
  refused, and nothing about the farmer is written in the log.
- **Never twice:** each event has its own ID. The same event sent 3 times is stored once and gives one call.
- **Stored with its source and time:** Trust AI or FPO, and when it arrived. FPO events are kept in a separate list,
  so they never show up as calls.
- **Checks before calling:** the farmer agreed to calls and is active, the crop cycle is the current one, and for an
  advisory, it is approved. Otherwise there is no call, and Trust AI is told why.
- **Demo farmers** are never really called (the call is pretended, with their test result).

## How to try it
Run `python mock-trust-ai/run_demo.py --dashboard`, open the mock (http://127.0.0.1:8090), choose a farmer and click
**Visit done · call farmer**. The call shows in Agrythm Connect's **Call Logs** (http://127.0.0.1:5174).

## What is left
- The calls for bill_ready and handover_confirmed (calls 02 to 04): their events are already received and stored.
- Merging to main (needs approval), then the real Trust AI sends to the same address.

For developers: `backend/weathercall/visits.py` (`handle_event`, `EVENT_CALLS`, `EVENT_ALIASES`, `STORED_ONLY`, FPO events in the `fpo_events` table),
`server.py` (`POST /api/trust-ai/events`), tests in `tests/test_visit_calls.py`. Secret: `TRUST_AI_WEBHOOK_SECRET`.
