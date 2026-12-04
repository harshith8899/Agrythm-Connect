# 2026_12_04 · Sprint 1 · ACK-105 · Mock farmers and "Add farmer" form

**Owner:** Harshith  **Branch:** feat/mock-trust-ai  **Status:** Done locally, approved, pushed

## What
The mock Trust AI now keeps its farmers in Agrythm Connect's farmer tables (ACK-104) instead of local JSON files.
Staff can add or edit a farmer, mark a visit done and approve an advisory from the mock dashboard.

## Changes
- Demo farmers are seeded into the tables once, marked as demo. Edits are never overwritten.
- **Edit farmer** form replaces "Own data".
- **Advisory**: write steps → Approve → Send advisory call. Any change makes a new draft version.
- **Team test phones only** (`TEAM_TEST_PHONES` in `mock-trust-ai/.env`). Other numbers are refused.
- Old `data/state.json` is imported once, then renamed `state.json.imported`.

## Files
- `mock-trust-ai/mock_trust_ai.py`, `server.py`, `run_demo.py`, `static/index.html`, `README.md`, `.env.example`
- `mock-trust-ai/tests/test_mock_trust_ai.py`: 19 tests, including add farmer → visit done → call placed

## Check it
```
python -m pytest -q mock-trust-ai/tests
python mock-trust-ai/run_demo.py --simulate
```
Then open http://127.0.0.1:8090. Set `TEAM_TEST_PHONES` in `mock-trust-ai/.env` first.

## Still open
- Local database file only. Loading into Supabase waits for team approval.
- Agrythm Connect's own dashboard lists these farmers once the reader is built (ACK-106).
