# ACK-79 · Test plan for the evening review with Sai

**Sprint 1 · 7 Dec 2026 · Harshith · Branch `feat/ack-79`**

## What changed after the morning review
1. **No observations, no acknowledgement call.** The agronomist types observations when pressing Visit done and does not add them later. With observations the call goes; without them there is no call at once (nothing new to tell the farmer), and it is not flagged.
2. **Missing data does not loop for ever.** Data that may still arrive (Trust AI not answering, no phone number, visit date missing, prescription not approved yet) is checked again every 30 minutes for up to 4 hours from when the visit came in. After 4 hours the call goes to **Needs Attention** with what is missing, for a person to fix. The alert shows in the mock Trust AI (farmer timeline) and in Agrythm Connect (System Status → Needs Attention, and Call Logs).
3. **Wrong data is still skipped at once:** no consent, inactive farmer, wrong crop cycle, a visit older than 7 days or in the future.

4 hours is a setting (`GATE0_VISIT_DATA_WAIT_HOURS`). For the demo it is set to 3 minutes so the end of the wait can be seen live.

## Setup (no real calls, no Sarvam credits)
Start the test demo with both waits at 3 minutes (in production they are 4 hours), from `mock-trust-ai`:
```
$env:GATE0_VISIT_DATA_WAIT_HOURS = '0.05'; $env:GATE0_VISIT_CALL_DELAY_HOURS = '0.05'; python .un_demo.py --dashboard --simulate
```
Run it between 09:00 and 18:00: a call planned later moves to 09:00 next morning (ACK-80).
Open the mock Trust AI (http://127.0.0.1:8090) and Agrythm Connect (http://127.0.0.1:5174) side by side.

## The cases to show
| # | Do this in the mock | What Agrythm Connect shows |
|---|---|---|
| 1 | Ravi (TA-F001): **Visit done** with observations typed in | Call placed (simulated) at once; *Completed*. The call details show the observations. |
| 2 | Shankrappa (TA-F002): **Visit done** with the observations box empty | *Skipped* at once: "No call: no observations were recorded at this visit". The mock shows the same. Not in Needs Attention. |
| 3 | A farmer with consent off: Visit done | *Skipped* at once: "No call consent". |
| 4 | **Add farmer** with consent on and no phone number, then **Visit done** with observations | *In Queue* while waiting; after 3 minutes *Needs Attention*: "Data still missing after 3 minutes: No phone number on file". The alert shows in the mock's timeline and in Agrythm Connect's System Status. |
| 5 | Any waiting call: **Cancel this call** | The wait stops; the call is *Cancelled*. (Branch `feat/cancel-call-queue`.) |

## Questions to agree with Sai
- Is 4 hours right for every call, or should an advisory wait less (for example 2 hours, so it still goes the same day)?
- Who looks at Needs Attention: the agronomist of that farmer, or an operations person?
- Should the agent read the observations aloud? It needs one new variable in the Sarvam visit agent (`observations_text`); Agrythm Connect sends it once `SARVAM_VISIT_OBSERVATIONS=on`.

## ACK-80 cases (event planner, branch `feat/ack-80`)
| # | Do this in the mock | What Agrythm Connect shows |
|---|---|---|
| 6 | Ravi (TA-F001): **Visit done** with observations | *In Queue*: "Visit done: calling at HH:MM, unless the advisory is approved before then". After 3 minutes: called, *Completed*. |
| 7 | TA-F003: **Visit done** with observations, then **approve and send the advisory** within 3 minutes | The advisory call goes at once. After 3 minutes the acknowledgement is *Skipped*: "the advisory call tells the farmer instead". |
| 8 | Any farmer: **Call** button in the Farmer Directory | Called at once (the manual "call now"). |

