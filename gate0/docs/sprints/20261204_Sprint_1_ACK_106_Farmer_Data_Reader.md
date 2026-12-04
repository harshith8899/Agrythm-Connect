# ACK-106 · Agrythm Connect reads the farmer details (and shows them)

**Sprint 1 · 4 Dec 2026 · Harshith · Status: done, pushed to the branch (PR #87), not merged to main**

## In one line
Agrythm Connect reads farmers from the farmer tables in one single place, and shows them in its **Farmer Directory**.

## What changed for you
- The **Farmer Directory** in Agrythm Connect shows the Trust AI farmers as normal farmer cards, with a blue
  **Trust AI** tag (and **Demo** for test farmers). Phone numbers are hidden except the last 4 digits.
- Edit and Delete are off for these farmers: they are changed in Trust AI (the mock), not here.
- The farmer tables are now in Agrythm Connect's **Supabase** database (the online database), not only on the laptop.

## Why "one single place" matters
Only one part of the code reads farmer details. When the real Trust AI is connected, only that one part changes.

## Found and fixed on the way
- A security switch on the online database (row level security) was missing on some tables. Fixed; six existing tables
  get it on the next deploy. Nothing changes for users.

## What is left (team decisions)
- The daily weather calls still use the farmer sheet. Switching them to these tables is a team decision.
- The online dashboard shows all this only after this work is merged and deployed.

For developers: `backend/weathercall/adapters/farm_data_reader.py`, `server.py` (`/api/farmers`), `db.py`,
`tests/test_farm_data_reader.py`. Turn on for the daily run with `GATE0_FARMERS=farm_data` (off).
