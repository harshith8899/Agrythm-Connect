# ACK-114: the incoming call (Sprint 2, 11 Dec 2026)

**Sprint 2 · 11 Dec 2026 · Harshith · Branch `feat/ack-114`**

## What the user decided (10 Dec)
- One agent, the advisory agent, answers the Agrythm number.
- A farmer hears the advisory if he missed it, or had finished hearing it, in the last 7 days.
- Advisory first, then one line offering today's weather.
- Farmers may ask anything. Inside our limits the agent answers; everything else is noted and goes to a person.

## What was built
- Agrythm Connect sends the line each farmer's advisory and weather, and reads the calls back into Call Logs as
  "Incoming call". Hearing the advisory cancels the calls still waiting to read it and plans the after-spray check.
- A question outside our limits becomes an escalation with an alert.
- A caller we do not know is welcomed; the question, name, village and crop are noted, and the team gets an alert.

## What went wrong on 10 Dec, and the fixes
| What was seen | Why | Fix |
|---|---|---|
| The agent asked "Am I speaking with" nobody, then ended the call | The line was moved to a new Sarvam deployment that received no farmer details | The agent now treats a call with no details as an incoming call from an unknown number (version 25) |
| That call is not in Call Logs | The server reads incoming calls from the weather agent only | Set `SARVAM_INBOUND_APP_ID` (see below) |
| The next call showed as 3:41 PM instead of 9:11 PM, and was dialled at once | After an incoming call the retry time was kept in UTC | Kept in Indian time |
| "Attempt 2, answered, 18 seconds" that never happened | Recovering an interrupted call took the farmer's own incoming call as ours | Incoming calls are skipped there |
| Thirteen "Not a registered farmer" rows | Chat tests in Sarvam were logged as farmer calls | Test calls are skipped |
| Visit and advisory calls showed the next try without a date | Only the time was sent to the dashboard | Date and time |

## Checks
Backend tests pass. Chat-tested: advisory then weather, "not now", weather already given, a price question, an unknown
caller. Not tested yet: a real phone call.

## Still to do (team)
1. Merge and deploy the code.
2. On Render set `SARVAM_INBOUND_DEPLOYMENT_ID` (the new deployment), `SARVAM_INBOUND_APP_ID` (the advisory agent) and
   `SARVAM_INBOUND_ADVISORY=on`, together with the visit settings (`TRUST_AI_*`, `SARVAM_VISIT_*`, identity on).
3. Move the Sarvam deployment to advisory agent version 26.
4. One real test call. Native review of the Hindi, Kannada and Telugu greetings.
