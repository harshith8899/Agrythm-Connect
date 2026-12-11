# ACK-104 · Where Agrythm Connect keeps farmer details

**Sprint 1 · 4 Dec 2026 · Harshith · Status: done, pushed to the branch (PR #87), not merged to main**

## In one line
Agrythm Connect now has its own place to store farmers and their farms, crops, field visits and advisories.

## Why
The real Trust AI system is not connected yet. So Agrythm Connect keeps the same kind of farmer details itself, and
can already work with them. When Trust AI is connected, the details will come from there instead.

## What is stored (6 tables)
| Table | Holds |
|---|---|
| Farmers | name, phone, language, village, district, agreed to calls (yes/no), active, demo or real |
| Farms | size, soil, land type, irrigation, GPS location (for the weather) |
| Crop cycles | which crop, variety, season, planting date, growth stage |
| Crop inputs | fertiliser, sprays, irrigation notes |
| Visits | which agronomist visited, when, what they saw |
| Advisories | the advice for the farmer (draft or approved), its version |

## Safety rules
- Only farmers who **agreed to calls** and are **active** can be called.
- **Demo (test) farmers are never really called.**
- Phone numbers are never shown in full on screens or saved in the code.

## What is left
- The field names may change when Trust AI shares its real structure.

For developers: `backend/weathercall/adapters/farm_data.py`, `docs/FARMER_DATA_MODEL.md`, `tests/test_farm_data.py`.
