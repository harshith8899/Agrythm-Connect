# The "did you spray?" call, and the answers in the sheet

**Sprint 2 · 23 Dec 2026 · Harshith · Status: built, not live; tested with simulated calls only**

## Why
The CEO wants to know whether the farmer did what was recommended, without anyone calling by hand.

## What it does
1. The advisory call says the products and doses and asks: "When will you spray?"
2. The morning after that day, a second call asks: "Did you spray?" No day said: the next morning.
3. Not done, and he says a new day: asked again after that day. Three of these calls at most.
4. Custom advisories have a tick box, "Call back to ask if it was done".
5. The answers go to the Google Sheet, in a tab of its own: "Agrythm calls".

## Checked
Automatic tests, and in the browser: a custom advisory was saved, approved, called (simulated) and its second call was booked.
Writing to a real Google Sheet is not tested: there is no key yet.

## Still open
- The new voice agent version: commit it, and set `SARVAM_VISIT_FOLLOWUP=on` with it.
- The Google key on the live server, with the sheet shared as Editor (GOOGLE_SHEET_SETUP.md).
- One real test call.
