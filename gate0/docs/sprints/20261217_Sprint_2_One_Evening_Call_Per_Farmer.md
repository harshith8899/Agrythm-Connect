# All visit and advisory calls at one time: one call and one message per farmer

**Sprint 2 · 17 to 18 Dec 2026 · Harshith · Asked by the CEO on 17 Dec · Status: branch `feat/saturday-field-test`, not merged**

## What it is
A setting in the dashboard, Settings, Calls: **All visit and advisory calls at one time**, e.g. 19:00. Off by default.
- Every visit and advisory of the day waits until that time.
- At that time **each farmer gets one call**, with every plot: first what was seen, then what to do
  ("Plot 190/8: ..., Plot 190/7: ...").
- The advice is read in that call. It does not wait for the FPO and does not ask about products.
- **All farmers are called at the same time** (up to 10 at once).
- After the call, **one WhatsApp message** with what was seen and what to do (`agrythm_visit_summary`).
- The farmer's other plots get the same call's result in Call Logs.

## How to check
Settings: set a time a few minutes ahead. In Mock Trust AI mark visits done and approve an advisory for a farmer with
two plots. At the set time one call rings, and Call Logs shows every plot with that call.

## Still open
The call template (greeting, agenda, content, call to action) is to be decided.

## For developers
`gate0/backend/weathercall/visits.py` (`EVENING`, `_evening_packet`, `_run_evening`, `_settle_merged`),
`app_settings.py` (`evening_call`), `SettingsView.jsx`, tests `test_evening_call.py`.
