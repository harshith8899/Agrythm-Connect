# ACK-89: the after-spray check (Sprint 2, 10 Dec 2026)

**Sprint 2 · 10 Dec 2026 · Harshith · Branch `feat/ack-83`, not committed yet**

## What the ticket asked
Schedule follow-ups from Follow-up Required results. Ask the farmer's planned spray time and call 2 hours after it to
check the spraying: when he sprayed, whether the dose, tank mix and method were as advised, any deviation for the
agronomist, and, if he did not spray, why (products, labour, weather, money, did not understand, other). An early
incoming call cancels or updates the check.

## What the user decided (10 Dec)
- Keep the check call at 08:00 the next morning, not 2 hours after spraying (also guardrail GR-11). The planned spray
  time is still asked and recorded, but not used to plan the call.
- A person is told only when the farmer did not understand the procedure. Other Follow-up Required results are
  recorded, with no automatic follow-up call.

## What was built
- The advisory call asks, after the farmer understood the steps, when he plans to spray. Saved as "Plans to spray".
- The after-spray check call (built the same day) asks one open question, "Can you tell me how you sprayed it?"
  (user: do not question him item by item). For an advisory step he did not mention it asks "Did you do this step?",
  and "When did you spray?" only if he did not say it. Only a higher dose, another product mixed in, or a crop
  problem is noted for the agronomist (user: do not escalate every small detail): the call becomes Escalation, waits
  for a person, and an alert "sprayed differently from the advisory" is raised. Smaller differences (his own measure,
  a skipped product or step, the time of day, the sprayer) are only recorded as "Other details" and the call is
  Completed.
- Not sprayed: the reason is saved as one of input unavailable, labour, weather, money, did not understand, other.
  The call is Follow-up Required, with no automatic call again.
- "Did not understand" (on the advisory call, or as the reason for not spraying) raises the alert "the farmer did not
  understand the advisory steps: please explain them". Nothing else alerts a person.
- The call's details on Call Logs list what was saved: plans to spray, sprayed at, not as advised, not sprayed because.
- Advisory agent version 19 to 21 (Sarvam): outputs `planned_spray_at`, `spray_time`, `deviation`, `barrier`.
  Chat-tested: a farmer who used 5 g per litre instead of 2.5 g and added urea (noted for Chetan Dabke, no blame),
  a farmer not sure of the dose (given the approved 2.5 g), and the planned time asked on the advisory call.

## Not done
- "An early incoming call cancels or updates the check": the incoming line is the weather agent, which does not talk
  about spraying, so an incoming call cannot tell us the farmer already sprayed. Left out; it needs the incoming agent
  to handle advisory topics first.

## Tests
`tests/test_spray_verification.py` (8): planned time recorded with the check still next morning, sprayed as advised,
a deviation escalated with an alert, a barrier recorded with no call again, "did not understand" alerts a person,
an unknown reason saved as other, the advisory not understood alerts a person, understood alerts nobody.
