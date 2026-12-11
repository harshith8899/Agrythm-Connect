# Sprint 2 progress summary (8 Dec 2026 18:15 to 9 Dec 2026)

**Harshith · Agrythm Connect, Gate Zero advisory calls**

## The flow now
1. **Visit done** in Trust AI: if the visit has observations, Agrythm Connect calls the farmer about 4 hours later
   (between 08:00 and 20:00) with a short summary of what the agronomist saw. No observations: no call.
2. **Advisory approved:** the FPO is told. Agrythm Connect waits 12 hours for the FPO (in practice the next morning).
3. **FPO presses Products ready:** the farmer is called with the bill and where to collect, never a date.
4. **FPO does not press it:** after the wait, the advisory call goes anyway. It says what the advisory needs and that
   the products are at the FPO, and asks whether the farmer has them. Yes: the steps, one at a time, then "Did you
   understand these steps?" (one more explanation if not). No: it asks when and calls again then.
5. **Every call** we place stays inside 08:00 to 20:00 (a call due at exactly 20:00 still goes and may run on);
   retries and call backs too. A farmer who asks to be called back is
   called again at that time.

## Tasks
| Task | What | Status |
|---|---|---|
| ACK-118 | FPO trigger and products-ready call; procurement check; written message by email until SMS; transcripts of simulated calls; ask who it is only on the first 3 calls; no "ji"; no collection date; observations summarised; one opening per call like the weather call; cleaner Call Logs | Pull request #88 open, not merged |
| ACK-83 | The advisory call without the FPO: 12-hour wait, products explained first, understanding check, call backs, retries inside the window (08:00-20:00); Refresh button on Call Logs; real-call test log with credits | Built and tested by text chat; waiting for a real-call test |

## Sarvam agents
- Advisory agent: versions 8 to 14 committed in this period; the local dashboard uses 14.
- Weather agent: versions 24 and 25 (who-is-it check only on the first calls, no "ji").
- Production (Render) still uses the older versions until its settings are changed.

## Tests
All suites pass on 9 Dec: gate0 654 (+9 skipped), mock Trust AI 22, Pilot 184; the frontend builds.

## Real-call testing and credits
Real phone calls are logged in `Real_Call_Test_Log` (Google Sheet in Drive Sprint_2), with the questions already
checked so they are not tested again. 3 real calls so far: about Rs 19.50 before GST.

## Open
- Follow-up calls after the advisory (spray timings), re-planning a changed advisory, advisory entry on the dashboard.
- Render settings for the new agent versions (the team).
- WhatsApp/SMS to the FPO and the farmer (ACK-71).
- Guardrails sheet: "Coverage Summary" shows #REF! errors.
