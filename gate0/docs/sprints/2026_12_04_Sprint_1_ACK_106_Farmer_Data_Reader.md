# 2026_12_04 · Sprint 1 · ACK-106 · Farmer data reader (A2)

**Owner:** Harshith  **Branch:** feat/mock-trust-ai  **Status:** Done, approved, pushed

## What
One reader through which Agrythm Connect gets farmers, farms, crop cycles, visits and advisories. Nothing else reads
the farmer tables, so switching to Trust AI later changes only this reader.

## Changes
- `FarmDataReader` behind two ports: `FarmerDataReader` (full profile) and `FarmerSource` (the daily run).
- Never raises: a failed read gives nothing plus a plain reason, so the daily run never stops.
- Demo farmers are never given to a calling run. Only the active crop cycle is used.
- Choose it with `GATE0_FARMERS=farm_data` (not switched on anywhere yet).
- Farmer Directory: the farmers from the farmer tables show as normal cards with the others, tagged **Trust AI** (and
  Demo), phone masked. They are changed in Trust AI, so no edit, delete or call button works for them.
- The farmer tables are now in the Agrythm Connect Supabase (schema `agrythm`, row level security on). The mock and
  `run_demo.py` use them there; the demo's call records stay in a local file.
- Fix: row level security was not switched on for a table whose `CREATE` follows a `--` comment line. Fixed in `db.py`.

## Files
- `backend/weathercall/adapters/farm_data_reader.py`, `contracts.py`, `ports.py`, `adapters/__init__.py`, `server.py`
- `backend/weathercall/db.py` (row level security fix), `frontend/src/components/FarmerDirectory.jsx`
- `mock-trust-ai/run_demo.py` (`--dashboard`, farmer tables in Supabase, `--local-farm-data`)
- `backend/tests/test_farm_data_reader.py`: 13 tests; `tests/test_db.py`: 1 new test

## Check it
```
cd gate0/backend
python -m pytest -q tests/test_farm_data_reader.py
```
See it in the dashboard: `python mock-trust-ai/run_demo.py --dashboard` (add `--simulate` for no real calls), open
http://127.0.0.1:5174, sign in with the demo login it prints, then Farmer Directory.

## Still open
- After this is merged and deployed, the hosted dashboard also lists the Trust AI (demo) farmers in the Farmer Directory.
- On that deploy, row level security is also switched on for six existing tables that missed it (`dash_live`,
  `dash_messages`, `dash_inbound`, `dash_incoming`, `dash_translations`, `visit_calls`). The backend is not affected.
- The daily weather run still uses the sheet; switching it to the reader is a team decision.
