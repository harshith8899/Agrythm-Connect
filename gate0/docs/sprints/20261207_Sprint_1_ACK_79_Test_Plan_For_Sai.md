# ACK-79 · Test plan for the evening review with Sai

**Sprint 1 · 7 Dec 2026 · Harshith · Branch `feat/ack-79`**

## What changed after the morning review
1. **No observations, no acknowledgement call.** The call goes only when the agronomist recorded observations at the visit. If none are recorded yet, the call waits and checks again every 30 minutes. If none come within 4 hours, there is no call: nothing new to tell the farmer, so it is not flagged either.
2. **Missing data does not loop for ever.** Data that may still arrive (Trust AI not answering, no phone number, visit date missing, prescription not approved yet) is checked again every 30 minutes for up to 4 hours from when the visit came in. After 4 hours the call goes to **Needs Attention** with what is missing, for a person to fix.
3. **Wrong data is still skipped at once:** no consent, inactive farmer, wrong crop cycle, a visit older than 7 days or in the future.

4 hours is a setting (`GATE0_VISIT_DATA_WAIT_HOURS`). For the demo it is set to 3 minutes so the end of the wait can be seen live.

## Setup (no real calls, no Sarvam credits)
Start the test demo with a 3-minute wait:
```
$env:GATE0_VISIT_DATA_WAIT_HOURS = '0.05'; python mock-trust-ai/run_demo.py --dashboard --simulate
```
Open the mock Trust AI (http://127.0.0.1:8090) and Agrythm Connect (http://127.0.0.1:5174) side by side.

## The cases to show
| # | Do this in the mock | What Agrythm Connect shows |
|---|---|---|
| 1 | Ravi (TA-F001): **Visit done** with observations typed in | Call placed (simulated) at once; *Completed*. The call details show the observations. |
| 2 | Shankrappa (TA-F002): **Visit done** with the observations box empty | *In Queue*: "Waiting: No observations recorded for this visit yet. Checking again at HH:MM". No call. |
| 3 | Wait 3 minutes | Case 2 becomes *Skipped*: "No call: no observations were recorded within the wait, nothing new to tell the farmer". Not in Needs Attention. |
| 4 | Same farmer: **Visit done** again, this time with observations | That visit is called at once. The earlier empty one still ends with no call (its own observations never came). |
| 5 | A farmer with consent off: Visit done | *Skipped* at once: "No call consent". |
| 6 | **Add farmer** with consent on and no phone number, then **Visit done** with observations | *In Queue* while waiting; after 3 minutes *Needs Attention*: "Data still missing after the wait: No phone number on file. Please check it in Trust AI". |
| 7 | Any waiting call: **Cancel this call** | The wait stops; the call is *Cancelled*. (Branch `feat/cancel-call-queue`.) |

## Questions to agree with Sai
- Is 4 hours right for every call, or should an advisory wait less (for example 2 hours, so it still goes the same day)?
- Who looks at Needs Attention: the agronomist of that farmer, or an operations person?
- Should the agent read the observations aloud? It needs one new variable in the Sarvam visit agent (`observations_text`); Agrythm Connect sends it once `SARVAM_VISIT_OBSERVATIONS=on`.
