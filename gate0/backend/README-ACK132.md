# ACK-132 | Watermelon 2026 local preview

Extract the archive, then open gate0/backend in Antigravity. Use Python 3.10+.
Install the dependency with python -m pip install "openpyxl>=3.1,<4".
Keep the XLSX export, review output, approval records and SQLite database private and outside Git.

## Inspect a Google Sheets Excel export

Run the following in the backend directory, replacing the quoted path with the downloaded file.
The scan only reads the local file. It does not dial, modify Drive, or create scheduled jobs.

    python -m weathercall.watermelon "Watermelon 2026.xlsx"

The report uses one-based tab positions including INDEX. A tab of 0 denotes INDEX issues.
The index field identifies the source row. Phone, plot and language flags indicate presence only.
Review each activity against its source lines. Each separate advisory header, date, plot tab and
application method defines a separate candidate. No label or product row is read as advice.
Blank dates stay unresolved. Soil data, historical sprays, bills, charts and scripts are excluded.
Only internal INDEX hyperlinks are used. Repair missing links with the owner before re-exporting.
Do not guess links from similar names. The scanner expects the Watermelon 2026 column labels.

## Local rehearsal

Use only synthetic identities and answers. The optional approval JSON is a local test fixture.
It is not a consent service or a substitute for authorized verification.
Use the snapshot and activity ID from the scan. For each selected entry supply distinct plot IDs,
a common farmer ID for the same verified farmer and all flags listed under needs.
Only include reviewed activities. Missing links cannot be overridden.

    {"snapshot":"REPLACE","approved":{"REPLACE_ID":{"farmer_id":"Demo1","plot_id":"PlotA","identity":true,"consent":true,"approval":true,"phone":true,"language":true,"plot":true}}}

    python -m weathercall.watermelon "Watermelon 2026.xlsx" --approval approval.json
    python -m weathercall.activity_preview agenda 2026-12-21
    python -m weathercall.activity_preview answer 2026-12-21 demo1 REPLACE_ID planned "This evening"
    python -m weathercall.activity_preview export progress.xlsx

Use a fresh folder for a new snapshot. The original bytes and response log stay in ack132-preview.sqlite.
The progress sheet points to the first row in a group. The scan lists every contributing row.
Use a new output filename each time. Review copies can contain private source data.
The snapshot is not synchronized with later changes to Drive.

## Verify without any private data

    python -m unittest discover -s tests -v
    python -m weathercall.activity_followup

The second command creates ACK132-demo.xlsx once. The included tests build a synthetic linked
workbook and exercise the parser and output. The standalone demo uses three simple activities.
To integrate, copy the weathercall and tests files into matching directories on feat/mock-trust-ai.
The preview is independent of the dashboard, scheduler, reviewer queue and Sarvam.
The existing live system must still verify identity, consent, dates, approvals, earlier calls and retry
limits. Never use the preview as a dialler. Complex Excel features have not been tested in desktop Excel.

## Dashboard integration

POST raw XLSX bytes to /api/trust-ai/activities/inspect with a signed ops_manager session
in the Authorization bearer header. The size limit is 2 MiB. The endpoint returns the scan
as JSON and does not store the workbook or trigger calls. The CLI handles rehearsal storage.


### Option C — simulated callback verification and output

In the admin overview, open **Activity follow-up · Watermelon**, Preview an original
XLSX, and Confirm import for review. Only uniquely linked, dated activities can be
selected in **Simulate callback response**. Enter synthetic data and the response
date, select the status, and record the answer, actual/revised dates, and optional
bill/receipt checks. Completion requires a confirmed actual date; missed calls
cannot confirm any fields. Download output Excel after saving.

The mock-response endpoint is POST /api/mock-trust-ai/api/activities/record and
requires an administrator session, the snapshot digest, activity ID, unique event
ID, and explicit mode=simulation. Replaying an identical event is idempotent.
A stale or conflicting replay is refused. It uses private SQLite storage and never
calls Sarvam, schedules work or writes to Google Drive. The output contains the
original worksheet XML and appended response tabs; every simulated response is
marked SIMULATED - NOT PILOT EVIDENCE. Do not upload it as a new source workbook.
Do not enter genuine farmer responses in the simulator.

A recommendation with no recommended application date or unique INDEX link remains
held for review. Confirm these fields with the workbook owner; the simulator will not
infer dates or farmers. Real callback extraction, dispatch, production consent,
pilot reconciliation and the final manual test are deliberately outside this rehearsal.
