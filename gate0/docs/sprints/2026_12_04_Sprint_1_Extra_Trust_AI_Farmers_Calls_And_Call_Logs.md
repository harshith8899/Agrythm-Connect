# Extra (no Jira task yet) · Calling Trust AI farmers from Agrythm Connect, and seeing those calls

**Sprint 1 · 4 Dec 2026 · Harshith · Status: done on the laptop, waiting for approval**
Closest Jira task: ACK-74 (Trust AI events start the same calls). Make a small task for this, or add it to ACK-74.

## In one line
Staff can call any Trust AI farmer from Agrythm Connect, choose which call, and see every call in **Call Logs**.

## What you can do now
1. **Call button on every Trust AI farmer card** (Farmer Directory). It asks which call:
   - **Weather call**: today's weather, like every other farmer;
   - **Visit acknowledgement call**: "the agronomist visited your field, the advisory is coming";
   - **Advisory call**: reads out the approved advisory (greyed out until the advisory is approved).
2. **"Already done, call again?"** If that call was already completed (weather today, or the same visit or advisory),
   it asks once more before calling.
3. **Demo farmers vs real farmers:**
   - the 3 demo farmers are **never really called**: the call is pretended, with their fixed test result
     (Completed, Unresolved, Human Escalation), so every case can be tested for free;
   - farmers you **add in the mock are real**: their calls (weather, visit, advisory) really ring their phone.
4. **Call Logs** now also lists the **visit acknowledgement and advisory calls**, next to the weather calls. Each
   row says which call it was and its result in plain words, for example "Completed: Advisory pending: approve the
   prescription" or "Human Escalation: Agronomist to review what the farmer reported".

## The 4 standard results (already used)
| Result | Means | Shows in Call Logs as |
|---|---|---|
| Completed | the farmer heard and understood | Completed |
| Follow-up Required | the farmer asked to be called later | Callback Requested |
| Human Escalation | the farmer reported a problem: a person must look | Needs Attention |
| Unresolved | the farmer was not reached | Unanswered / Failed |

The full 14-step call tracking (ACK-76) and storing these 4 results in their own fields (ACK-75) are separate Sprint 1
tasks (Neha). This work is ready for them.

## How to try it
Run `python mock-trust-ai/run_demo.py --dashboard`, open http://127.0.0.1:5174 and sign in with the login it prints.
- Farmer Directory → **Call** on Ravi Kumar Patil → Visit acknowledgement: no phone rings, Call Logs shows Completed.
- Same on Lakshmi Devi: Call Logs shows Needs Attention (the farmer reported a problem).
- Same on a farmer you added with your phone: **your phone rings**.

## Also fixed
- The mock's terminal printed an error (WinError 10053) when the browser stopped waiting for the weather. Fixed.

## What is left
- On the next deploy the online database gets one new column (no effect on existing farmers).

For developers: `server.py` (`/api/farmers/<id>/call-options`, `/trust-ai-call`, `visit_call_rows` in `/api/calls`),
`visits.py` (`place_by_hand`, demo farmers simulated), `service.py` (Trust AI copies, `SIM_PHONE` never dialled),
`adapters/dialers.py` (`ScenarioVisitDialler`), `FarmerDirectory.jsx`, `WeatherVisualBadge.jsx`,
`tests/test_trust_ai_calls.py`.
