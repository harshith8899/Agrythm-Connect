# ACK-83: the advisory call (Sprint 2, 9 Dec 2026)

**Sprint 2 · 9 Dec 2026 · Harshith · Branch `feat/ack-83` (built on `feat/ack-118-email`), not committed yet: waiting for the user's real-call test**

## What the user asked
The FPO may never press "Products ready". So the advisory call must not depend on it: wait a fixed time after the
agronomist approves the advisory, then call the farmer directly. On the call, ask whether the farmer has the products
from the advisory. Yes: give the advisory. No: ask when they will have them and call again then. After the advisory,
make sure the farmer understood it. No need for the farmer to repeat the plan back. Follow-ups after the advisory
(spray timings) come later.

## What was built
- **12-hour wait.** An approved advisory waits 12 hours for the FPO (`GATE0_ADVISORY_FPO_WAIT`, default 12; first built
  as 24, changed the same day). If the FPO presses Products ready in that time, the products-ready call goes as before
  (ACK-118). If not, the advisory call goes after 12 hours. A time outside the call window (08:00 to 20:00) moves to its
  next start, so in practice the call goes the next morning at 08:00.
- **Products first (already from ACK-118).** The call first says what the advisory needs and that the products are at
  the FPO, then asks whether the farmer has them (he may not know he had to get them). No: it settles a time
  and calls again then (next morning if no time); after 3 "not yet" a person is asked to help.
- **Did the farmer understand?** After the last step the agent asks "Did you understand these steps?". If not, it
  explains once more, slower and in simpler words, with the same products, numbers and timings, and asks again. It
  never asks the farmer to say the plan back. A third explanation is not given: the agronomist will call.
- **Saved with the call** as `understood`: Understood, Understood after one repeat, or Not understood. Not understood is
  Follow-up Required ("the agronomist to explain it") and is not called again automatically. It shows on the call in
  Call Logs.
- **Call backs and retries inside 08:00 to 20:00** (the call window, set by the user on 9 Dec; it was 09:00 to 18:00). A farmer who asks to be called back ("call me after ten minutes") is
  called again then, up to 2 times per call. A retry after a missed call that would fall after 20:00 moves to 08:00 the
  next day. A farmer asking for a time outside the window is called at its next start: only our calls follow the
  window. A call due at exactly 20:00 is placed and may run past 20:00. Found on a real call on 9 Dec, where the farmer's "call me after ten minutes" was not acted on.
- **Sarvam advisory agent version 12** (new output variable `understood`), then **version 13** (products and FPO
  explained before asking, call-back hours 09:00-18:00, call-back time as a date and time, an answered question is not
  saved as a problem), then **version 14** (call-back hours 8 AM to 8 PM; a time outside them is moved to the nearest
  time inside). Tested by text chat: the farmer asked "how
  much powder?", the agent explained the dose again, the farmer understood, and Sarvam saved `after_repeat`.
- Simulated calls ask the same question and report `understood`.

## Also on 9 Dec
- **Refresh button on Call Logs** in the Agrythm Connect dashboard, next to the Outgoing and Incoming counts: it loads
  the latest calls.
- **Real-call test log** (Google Sheet `Real_Call_Test_Log` in Drive Sprint_2; git ignores Excel files, so Drive is the copy
  to keep up to date): every real
  phone call made for testing, what was said, what went wrong, what fixed it, and the estimated credits (Rs 3.50 per
  started minute plus Rs 0.20 per started 30 seconds, before GST). A "Questions tested" sheet lists what was already
  checked so the same dialogue is not paid for twice. 3 real calls so far (7 and 9 Dec): about Rs 19.50.

## After-spray check and weather (10 Dec 2026)
- After an advisory the farmer understood, Agrythm Connect calls him at 08:00 the next morning: did he spray, how does
  the crop look. Shown on Call Logs as "After-spray check call". Not sprayed = Follow-up Required; a problem = escalation.
- If the farmer asks about the weather on any advisory call, the agent says "give me a second" and fetches today's
  weather from Agrythm Connect. Needs the team to set the tool token on Render and in Sarvam (docs/SARVAM_VISIT_AGENT.md,
  version 19); until then the agent says sorry, the weather is not available right now.
- Tests: `tests/test_spray_check.py` (9), `tests/test_agent_weather.py` (5).

## Not done yet (agreed for later)
- From the ticket: re-planning when an advisory changes before or after the call; advisory entry and approval on the
  Agrythm Connect dashboard (the Trust AI mock approves advisories for now).

## Tests
`tests/test_advisory_call.py` (10): the 12-hour wait and the call after it, night times moved to 08:00, the setting,
the three understanding results and their outcomes, no automatic call again when not understood, the result saved and
shown, the simulated call. `tests/test_call_back_and_window.py` (6): call me in ten minutes, a clock time, a call back
after 20:00, exactly 20:00 kept, before 08:00, the limit of 2, no products plus a question, a retry after 20:00;
`tests/test_event_planner.py`: a call planned for exactly 20:00 is placed. All gate0 tests pass (654).
