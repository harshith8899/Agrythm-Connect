# Mock Trust AI loads faster

**Sprint 2 · 19 Dec 2026 · Harshith · Status: waiting for review**

## Why it was slow
The server is in Singapore and the database in Mumbai, so every question to the database is a long trip. The home page asked
one question per farmer, so it got slower with every import.

## What changed
- The home page asks once for all farmers, however many there are.
- The farmer list, the overview, the calls and the cases are fetched at the same time, not one after the other.
- Database connections are kept and used again.
- The overview no longer downloads the FPO bill photos. A farmer's own page still shows them.

## Measured (local Postgres, 43 farmers, 40 ms added to each question; live times differ)
| | Before | After |
|---|---|---|
| Home page | 3.3 s | 1.0 s |
| Cases on a farmer's page | 1.0 s | 0.5 s |
| 12 requests at once | 11.1 s | 3.3 s |

## Not solved here
After about 15 minutes without use the free Render server sleeps, and the first load waits for it to wake.

## For developers
`mock_trust_ai.py` (`admin_overview`, `farmer_cases`), `fpo_bills.py` (`list_bills(photos=False)`), `db.py` (`own_connection`),
`farm_data_reader.py`, `panels.js`; tests `mock-trust-ai/tests/test_overview_speed.py`.
