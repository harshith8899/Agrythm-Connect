# Adding, deleting and changing agronomists and FPOs

**Sprint 2 · 19 Dec 2026 · Harshith · Status: merged into `main` on 19 Dec 2026**

## Where
- **Mock Trust AI:** Admin, two boxes near the top of the page.
- Agrythm Connect only shows the names, on the farmer's card. Its page for them was removed the same day: it changed the same list.

## What you can do
| | How |
|---|---|
| Add | type the name, Add. An FPO can have an email, for its bill reminders |
| Delete | Delete beside the name. With farmers, you first choose who takes them over |
| Change for one farmer | Mock Trust AI: tick the farmer, or Edit farmer |
| Change for several | Mock Trust AI: tick the farmers, "Give chosen farmers to…", Change |
| Add while working | in Add farmer and Import from Excel: "Add a new agronomist…", "Add a new FPO…" |

## Rules
- There is one list, kept in Trust AI. Only an administrator can change it.
- An agronomist's open cases and bills waiting for review go to the new one. An FPO's unfinished bills go to the new FPO.
- A farmer can have no FPO: they are then called without waiting for an FPO's bill.
- What is already recorded keeps the old name.
- Importing the sheet again keeps the agronomist and FPO chosen in the dashboard. The ones chosen in the import are for new farmers.
- The farmer hears the agronomist's name on the call, so write it as it should be said.

## For developers
`mock_trust_ai.py` (`agronomists`, `fpos`; tables `mock_agronomists`, `mock_fpos`), `trust_ai_demo/server.py`, `weathercall/server.py`
(administrator check), `panels.js`; tests `test_agronomists.py`, `test_fpos.py`, `test_agronomists_hosted.py`.
