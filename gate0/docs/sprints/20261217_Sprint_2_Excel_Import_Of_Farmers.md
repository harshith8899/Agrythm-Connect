# Import farmers and plots from the agronomist's Excel sheet

**Sprint 2 · 17 Dec 2026 · Harshith · For the field test on 19 Dec · Status: merged into `main` on 18 Dec 2026; every farmer and the missing-details flags merged on 19 Dec 2026**

## What it is
Until the real Trust AI is ready, farmers come from the agronomist's Excel workbook (an INDEX sheet and one sheet per plot).
In Mock Trust AI: Admin, **Import from Excel**.
1. Choose the workbook. Every farmer in INDEX is imported, whatever the row's colour (changed 19 Dec).
   To import only some, type their Sl No.
2. Choose the agronomist and FPO, then **Check the sheet**. A table shows what will be imported, with the whole phone
   number so a wrong one is seen, and notes such as "no mobile number".
3. **Import**.

## What it takes
- One record per plot, named by survey and hissa number (e.g. "Sy 190/8"). A farmer with two plots has two records.
- Name, phone, village, acres and language from INDEX.
- District and State from INDEX if those columns are there. If not, the import finds them from the village name, in India
  Post's directory. If a village name is in more than one district, it does not guess: it asks you to set it.
- From each plot's sheet: variety, planting date, soil test values and the field work done since planting.
- Importing again updates the same plots and keeps their advisories and calls. A phone number typed by hand stays when the
  sheet has none, and one added to the sheet later goes to the same farmer.
- A farmer without a phone number is imported but not called. Importing never starts a call.
- No consent step: every farmer on the sheet has given consent.

## Missing details (19 Dec)
Every farmer needs a name, phone number, language and village. A row without one is still imported, and what is missing is
flagged in red: in its cell when you check the sheet, then in the farmer lists and on the farmer's page until it is added.
- You can type a missing detail in its red box before you import. The same farmer's other plots get the same number and
  language. Boxes left empty stay flagged. (Merged 19 Dec.)
- No phone number, or a wrong one: the farmer is not called.
- No language: calls use Kannada until one is chosen.
- A row with only a Sl No. is skipped.

## Importing the sheet again (19 Dec)
Rows may be put in, moved or corrected: nobody is added twice. The Sl No. is not used to tell farmers apart, because it shifts.
- A farmer is known by the phone number, or the name and village; a plot by its survey number, its tab or its planting date.
- **Check the sheet** marks these rows "Already here: updated".
- A farmer whose calls were stopped stays stopped.
- If a farmer's name, phone, tab and planting date all change at once, the row counts as a new farmer.

(Built on the branch `feat/import-no-duplicates`, not merged yet.)

## Rules
The farmer data is sensitive: it stays on the local computer, is never put in git. Only village names are sent out,
to find the district.

## For developers
`gate0/backend/trust_ai_demo/sheet_import.py`, `mock_trust_ai.py` (`import_plots`), `server.py` (`/api/import`),
tests `mock-trust-ai/tests/test_sheet_import.py`.
