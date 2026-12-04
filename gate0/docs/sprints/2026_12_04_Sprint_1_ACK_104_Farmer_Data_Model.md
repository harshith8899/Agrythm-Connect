# 2026_12_04 · Sprint 1 · ACK-104 · Farmer data model

**Owner:** Harshith  **Branch:** feat/mock-trust-ai  **Status:** Done locally, approved, pushed

## What
Agrythm Connect's own tables for farmer data, so Agrythm Connect can run before the Trust AI API is available.

## Tables
farmers, farms (with GPS), crop_cycles, crop_inputs, visits, advisories.

## Files
- `backend/weathercall/adapters/farm_data.py`: the tables and the demo-farmer guard
- `docs/FARMER_DATA_MODEL.md`: every table and field explained
- `backend/tests/test_farm_data.py`: 11 tests

## Safety
- New farmers are demo farmers until marked real. A real calling run never calls them.
- Only consented, active farmers with a phone are callable.
- No phone numbers in summaries or git.

## Check it
```
cd gate0/backend
python -m pytest -q tests/test_farm_data.py
python -m weathercall.adapters.farm_data
```

## Still open
- Tables are created in local SQLite only. They are created in Supabase when the team approves it.
- Field names may change once the real Trust AI schema is shared (task A1).
