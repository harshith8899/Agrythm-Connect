# Connect the agronomist's Google Sheet

**Sprint 2 · 19 Dec 2026 · Harshith · Status: merged into `main` on 19 Dec 2026; the Google set-up below is still to be done**

## What it does
In ChatGPT or Claude, with the Agrythm connect MCP, say: "Read today's field visits." The tool `read_field_notes` opens the live
Google Sheet and shows each farmer's observations and the message for the farmer. It also reads the notes behind the cells, which
the chat apps' own Google connectors may not show.

The agronomist's tabs are only read. A visit is recorded, or a farmer called, only after you say yes. What the farmers answer is written
to a tab of its own, **Agrythm calls** (see below).

## Set it up once (about 15 minutes)
1. Open https://console.cloud.google.com with the Agrythm account. Create a project, for example "Agrythm Connect".
2. **APIs & Services, Library:** search for **Google Drive API** and press **Enable**. Do the same for **Google Sheets API**.
3. **IAM & Admin, Service Accounts, Create service account:** name it "agrythm-sheet". It needs no role. Press Done.
4. Open it, **Keys, Add key, Create new key, JSON**. A file is downloaded. It is a secret: do not send it in a chat or put it in git.
5. The sheet's owner opens the sheet, presses **Share**, adds the service account's address (it ends in
   `iam.gserviceaccount.com`) and chooses **Editor**. (With Viewer the sheet is read, but no answers are written.)
6. **Render, Agrythm-Connect, Environment:** add
   - `GOOGLE_SHEETS_KEY`: the whole text of the downloaded file
   - `FIELD_SHEET`: the sheet's link

   Save. Render restarts the server.
7. Delete the downloaded file. Then ask ChatGPT or Claude: "Read the recent field visits."

## How the agronomist writes a visit
At the bottom of the farmer's tab, as now:

| Column A | Column B |
|---|---|
| Field observation | the date, with what was seen in the cell's note |
| (farmer)'s note | the date, with the message for the farmer in the cell's note |

Text typed in the cells beside the date is read too. The farmer's name in INDEX must link to the farmer's tab.

## Product advisories from the sheet (23 Dec 2026)
Say: "Which advisories are new in the sheet?" and then "Prepare the one for <farmer>."
- The newest product table of the farmer's tab is read: application method, brand, technical name and dosage. **Prices, pieces, totals
  and billing are never read.**
- The agronomist's script ("Farmer-call script") is compared with the table. A different dose, a product missing in the script, an empty
  dose or a date that has passed stops it, and it says what to correct in the sheet.
- An empty dose does not stop it when the script names the product with the "schedule", or names a trap: the call uses those words. A
  product that is in neither is not said, and the list shows it.
- A script that is only about the visit (no doses) does not stop it, also when it names a product in passing. In the sheet of
  23 Dec 2026 all scripts are like this. Send that one as the visit call; the products are a call of their own.
- After your yes a **draft** is saved in Mock Trust AI. It never approves and never calls. The call goes out when the draft is approved.
- What the farmer hears is made from the table, not from the script. Names are searched only as written in English letters.
- Spray rows next to each other count as one tank, in the order of the table. Check this in the draft.

## Fetch and Trigger (since 26 Dec 2026)

1. **Fetch all** (top of the page, Admin and agronomist) or **Fetch** in one farmer's Advisory box. The newest advisory and visit observations of the sheet go into the farmer's own box as a draft, with the name, for example "4th Advisory, 26 December". Nothing is approved and nobody is called. An agronomist gets only their own farmers.
2. The farmer list shows how each box stands: New advisory, Needs a check, Corrected here, Different in the sheet, Approved, Sheet is empty. What was written or corrected in the box is never replaced by itself: **Use the sheet's** does that.
3. The list beside the advisory's name has the older advisories of the sheet too. A chosen one stays until the sheet has a newer one, and is marked as older before a call. The Visit box has the same: Fetch, and a list of the visits of the last 14 days. One already sent, or older than 7 days, cannot be chosen.
4. Open a farmer, read the script, correct it if needed, then **Approve and call**.
5. Many together (Admin): **Trigger**, choose, **Trigger**, then **Yes, call them**. Each farmer is called with what is in the box. The calls start about a minute later, or when the calling hours begin.

New farmers first: **Import from Excel** (without a file it also reads the live sheet). Four calls run at the same time (`GATE0_CALL_LINES`),
the others follow. A farmer with observations and an advisory, or with two plots, gets one call. A visit older than 7 days is not called.
In the chat: "Call all advisories of the sheet" (advisories only).

## The tab "Agrythm calls" (23 Dec 2026)
Made by itself with the first answer. One line per advisory, updated after every call:
Call no., Farmer, Village, Plot, Advice given on, Understood, Will do it on, Done?, Done on, Problem or reason, Next call, Last update.
- The agronomist's own tabs are never written to: other charts stand right beside his product tables.
- The line is found by its call number, so do not change column A. Sorting is fine. Notes of your own go to the right of the last column.
- Real calls only. No phone numbers and no prices.
- If Google does not answer, or the key is not set yet, the lines wait and are written later. An alert says why.

## Good to know
- Say a date ("19 December"), or "recent" for the last 14 days.
- Farmers must be imported first. A visit of a farmer who is not in the dashboard is shown, and says so.
- It says when a visit is already recorded, so it is not recorded twice.
- A visit written down later keeps its own date. Observations can have 2,000 characters (before: 1,000, the rest was cut off).
- Phone numbers written in a note are left out.

## For developers
`trust_ai_demo/sheet_notes.py`, `mock_trust_ai.py` (`field_notes`, `visit_date`), `GET /api/field-notes`, `mock-trust-ai/mcp_server.py`
(`read_field_notes`). Advisories: `sheet_advisories.py`, `sheet_boxes.py`, `GET /api/sheet-advisories`, `POST /api/sheet/fetch`, `POST /api/sheet/take`, `GET /api/sheet/boxes`, `POST /api/sheet/trigger`, `read_sheet_advisories`, `draft_sheet_advisory`.
Tests: `test_sheet_notes.py`, `test_sheet_advisories.py` in `mock-trust-ai/tests`.
