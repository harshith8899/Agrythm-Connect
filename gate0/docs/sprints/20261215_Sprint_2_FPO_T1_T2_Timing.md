# FPO timing: the T+1 / T+2 rule

**Sprint 2 · 15 Dec 2026 · Harshith · Decided in the meeting of 13 Dec · Status: branch `feat/fpo-t1-t2`, not merged**

## The rule
- **T** is the day the advisory is approved (an approval after 18:00 counts as the next day).
- The **FPO has until 21:00 on T+1** to upload the bill. Until then the FPO gets a reminder email every 3 hours in
  working hours (each FPO's own email, set in Mock Trust AI).
- **Bill in time:** the farmer is called at once, and gets the dosage in writing.
- **No bill:** the farmer gets a check call at **08:00 on T+2**.
- In Testing mode the deadline is 3 minutes and the reminder comes every minute.

## How to check
Local demo in Testing mode: approve a Product advisory and do not upload a bill. Reminder emails come each minute,
and the check call about 3 minutes later.

## For developers
`gate0/backend/weathercall/visits.py` (`fpo_window`), `app_settings.py`, tests `test_fpo_t1_reminders.py`.
