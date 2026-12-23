# The "did you spray?" call, and the answers in the sheet

**Sprint 2 · 23 Dec 2026 · Harshith · Status: built, not live; tested with simulated calls only**

## Why
The CEO wants to know whether the farmer did what was recommended, without anyone calling by hand.

## What it does
1. The advisory call says the products and doses and asks: "When will you spray?"
2. 6 hours after the time he said, a second call asks: "Did you spray?" Only a day said: the morning after it. Nothing said: 6 hours
   after the first call. Outside the calling hours it waits for their next start. The 6 hours can be changed in Settings.
3. Not done, and he says a new day: asked again after that time. Three of these calls at most.
4. Custom advisories have a tick box, "Call back to ask if it was done".
5. The answers go to the Google Sheet, in a tab of its own: "Agrythm calls".

## Checked
Automatic tests, and in the browser: a custom advisory was saved, approved, called (simulated) and its second call was booked.
Writing to a real Google Sheet is not tested: there is no key yet.

## Still open
- After going live: open Settings and check that "Did you spray?" call says 6 hours after. A value saved before stays.
- The new voice agent version: commit it, and set `SARVAM_VISIT_FOLLOWUP=on` with it.
- The Google key on the live server, with the sheet shared as Editor (GOOGLE_SHEET_SETUP.md).
- One real test call.
