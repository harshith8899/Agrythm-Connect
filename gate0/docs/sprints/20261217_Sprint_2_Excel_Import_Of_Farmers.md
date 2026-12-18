# Import farmers and plots from the agronomist's Excel sheet

**Sprint 2 · 17 Dec 2026 · Harshith · For the field test on 19 Dec · Status: branch `feat/saturday-field-test`, not merged**

## What it is
Until the real Trust AI is ready, farmers come from the agronomist's Excel workbook (an INDEX sheet and one sheet per plot).
In Mock Trust AI: Admin, **Import from Excel**.
1. Choose the workbook. By default it takes the rows marked pink in INDEX, or you type the Sl No. you want.
2. Choose the agronomist and FPO, then **Check the sheet**. A table shows what will be imported, with the whole phone
   number so a wrong one is seen, and notes such as "no mobile number".
3. **Import**.

## What it takes
- One record per plot, named by survey and hissa number (e.g. "Sy 190/8"). A farmer with two plots has two records.
- Name, phone, village, acres and language from INDEX.
- District and State from INDEX if those columns are there. If not, the import finds them from the village name, in India
  Post's directory. If a village name is in more than one district, it does not guess: it asks you to set it.
- From each plot's sheet: variety, planting date, soil test values and the field work done since planting.
- Importing again updates the same plots and keeps their advisories and calls.
- No consent step: every farmer on the sheet has given consent.

## Rules
The farmer data is sensitive: it stays on the local computer, is never put in git. Only village names are sent out,
to find the district.

## For developers
`gate0/backend/trust_ai_demo/sheet_import.py`, `mock_trust_ai.py` (`import_plots`), `server.py` (`/api/import`),
tests `mock-trust-ai/tests/test_sheet_import.py`.
