# ACK-80 · Event planner: when the visit acknowledgement call goes

**Sprint 1 · 7 Dec 2026 · Harshith · Branch `feat/ack-80` (built on `feat/ack-79` and `feat/cancel-call-queue`), not merged**

## The three ideas and the choice
- **Chetan:** two buttons in Trust AI, *Visit done* and *Call farmers*: a farmer is called only after someone presses Call.
- **Sai:** an acknowledgement call on its own is not worth it; call only with additional information.
- **Harshith (chosen, 7 Dec):** one button, *Visit done*; everything else is automatic.

Why: nobody has to remember a second click (Sai asked "what if I forget?"), the farmer never gets two calls close
together, and Sai's rule is kept (no observations, no call). For an urgent case the Call button in Agrythm Connect's
Farmer Directory still calls at once. To tell Chetan, since it replaces his two-button idea.

## How it works
1. The agronomist presses **Visit done** in Trust AI, with the observations typed in.
2. No observations: no acknowledgement call at all (ACK-79).
3. With observations: Agrythm Connect plans the call **4 hours later** (setting `GATE0_VISIT_CALL_DELAY_HOURS`).
4. The planned time is kept **between 09:00 and 18:00** (Sai: no calls at night). Later than 18:00 moves to 09:00 the
   next morning; earlier than 09:00 moves to 09:00 the same day.
5. When the time comes, the farmer is checked again (consent, crop cycle, observations, phone). Then:
   - **the advisory was approved in the meantime** → no acknowledgement call; the advisory call tells the farmer instead;
   - **otherwise** → the acknowledgement call goes, with the usual retries.
6. Until then the call shows **In Queue** in Call Logs ("Visit done: calling at 07 Dec 15:30, unless the advisory is
   approved before then") and can be cancelled like any waiting call.

Never delayed: the advisory call itself, and the Call button (by hand). `GATE0_VISIT_CALL_DELAY_HOURS=0` calls at once.

## What changed
- `gate0/backend/weathercall/visits.py`: the planned first call (`_planned_time`, `_advisory_since`), run by the
  same queue as retries.
- `mock-trust-ai/static/index.html`: one button, **Visit done**, with a line saying what Agrythm Connect does next.
- Tests: `gate0/backend/tests/test_event_planner.py` (11). Older tests that expect the call at once set the delay to 0.

## Tested on 7 Dec 2026 (simulated calls, no Sarvam)
All suites pass (gate0 582 + 9 skipped, mock 19, Pilot 184). Live in the test demo with a 3-minute delay: a visit with
observations waited and was then called; a visit whose advisory was approved during the wait got the advisory call at
once and no acknowledgement call.

## To agree
- 4 hours or 6? (a setting)
- 09:00 to 18:00 as Sai suggested? (fixed in code today; can become a setting)
