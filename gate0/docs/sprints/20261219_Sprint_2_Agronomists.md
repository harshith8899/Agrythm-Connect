# Adding, deleting and changing agronomists

**Sprint 2 · 19 Dec 2026 · Harshith · Status: built and tested on the branch `feat/manage-agronomists`, not merged yet**

Before, the list had two made-up names and whoever was already on a farmer. A new agronomist could not be added.

## What you can do, in both dashboards
| | Mock Trust AI (Admin) | Agrythm Connect (Farmer Directory) |
|---|---|---|
| Add | Agronomists, at the bottom of the page. Also in Add farmer and Import from Excel: "Add a new agronomist…" | Agronomists, at the top |
| Delete | Agronomists, Delete | the bin beside the name |
| Change a farmer's agronomist | tick the farmers, choose the agronomist, Change agronomist | on the farmer's card |

## Rules
- Both dashboards use the same list. Only an administrator can change it.
- An agronomist who has farmers is deleted only after you choose who takes them over.
- Open cases and bills waiting for review go to the new agronomist too. Past visits and advisories keep the old name.
- Add farmer and Import from Excel now ask for the agronomist. Before, a farmer added by hand got a made-up name.
- The farmer hears the agronomist's name on the call, so write it as it should be said.

## For developers
`mock_trust_ai.py` (`agronomists`, table `mock_agronomists`), `trust_ai_demo/server.py`, `weathercall/server.py` (administrator check),
`AgronomistsPanel.jsx`, `panels.js`; tests `mock-trust-ai/tests/test_agronomists.py`, `gate0/backend/tests/test_agronomists_hosted.py`.
