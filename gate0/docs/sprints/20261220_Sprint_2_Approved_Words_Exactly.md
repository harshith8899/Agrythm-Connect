# The farmer hears the approved words exactly

**Sprint 2 · 20 Dec 2026 · Asked by the user, after a patch by Dot · Status: built and tested, not checked on a real call yet**

## Why
A custom advisory was turned into points before the call. On a real call on 20 Dec, 3 points became 4, and two things were
left out: the moth noted for the next spray review, and the FPO preparing the advisory.

## What it is
- The farmer hears the approved custom advisory word for word, one-way and two-way.
- **Typed in another language?** The page says so. Approve first shows "What the farmer will hear in Kannada". The agronomist
  reads it, corrects it if needed, and approves again. Nobody is called before that.
- The translation is checked line by line: the same lines and the same numbers in each.
- Changed advice needs a new translation and a new approval.
- **Tick box "This is the complete call script"**: the text has its own greeting and goodbye, so none is added on a one-way call.

- **Words for one day only**: "today", "yesterday", "tomorrow" or "43 days old" are pointed out before approving, in all four
  languages, because the call may be on another day (a real call on 20 Dec said "today" for a visit on the 19th).

Not changed: rough observation notes still become points, and advice with a product dose is never one-way.

## Still open
- All the day's calls at one time: several plots in one call are told in the agent's own words, always two-way.
- On a two-way call the greeting in a complete script is said after the agent's own.

## For developers
`call_script.py` (`translate_advice`, `translation_problem`), `visits.py` (`_one_way_message`), `mock_trust_ai.py`
(`translate_advisory`, `_check_language`), `mock-trust-ai.html`, columns `advisories.spoken` and `full_script`, agent version 42.
