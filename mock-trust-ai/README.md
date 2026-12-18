# Mock Trust AI

A stand-in for the Trust AI application, with three made-up demo farmers. It lets us build and tune call 01
(field visit acknowledgement) before the real Trust AI API is given. It is not part of the product: when the real API
arrives, Agrythm Connect's `TRUST_AI_BASE_URL` points there and this folder is dropped.

## What it shows
For each demo farmer: land record (village, survey number), farm (acres, land type, soil, GPS), weather at the farm
(Open-Meteo, best_match model, or the farm's own weather station), crop status (crop, variety, establishment method,
planned and actual planting date), basal inputs (DAP, Urea, Potash, FYM), seed treatment, sprays and irrigation.

## The flow
1. **Visit done**: records the visit (with its observations) and sends a signed `visit_completed` event to Agrythm Connect. Agrythm Connect reads
   the farmer from the mock, checks consent and crop cycle, and calls them with the Sarvam **Advisory** agent: who
   visited, and that the advisory is being prepared.
2. **Send advisory call** (once the advisory is approved): the button sends a signed
   `prescription_approved` event; Agrythm Connect calls the farmer with the same agent, which reads out that prescription
   exactly and checks it was understood. Nothing is read out unless the prescription is approved.
3. Agrythm Connect writes the outcome back; it shows on the farmer's timeline (Completed, Follow-up Required, Human Escalation
   or Unresolved, with the next step).

## Farmers and data (ACK-105)
- The farmers live in **Agrythm Connect's farmer tables** (ACK-104: farmers, farms, crop_cycles, crop_inputs, visits,
  advisories), in the **Agrythm Connect Supabase database** (schema `agrythm`, from `GATE0_DATABASE_URL` in `gate0/.env`).
  `run_demo.py --local-farm-data` keeps them in the local file `mock-trust-ai/data/connect-demo.db` (not in git) instead;
  so does a run without `GATE0_DATABASE_URL`. The mock's own record of events and outcomes is in `mock_trust_ai_events`
  and `mock_trust_ai_outcomes` next to them (mock only: drop both when the real Trust AI comes).
  `demo_data.json` is only the seed: a missing demo farmer is added once, marked as demo. Edits are never overwritten.
- **+ Add farmer**: name, village, district, phone, call language and consent. Farm, crop and a **draft** advisory start
  from the default demo data; the village is looked up on Open-Meteo for the farm GPS.
- **Edit farmer**: change any farmer, farm or crop field; saved straight into the tables.
- **Advisory**: write the steps, **Approve**, then **Send advisory call**. A changed advisory becomes a new draft version
  and must be approved again, so an old version is never read out.
- **Demo farmers vs real farmers (4 Dec 2026).** The 3 demo farmers (TA-F001 to TA-F003) are for testing: they have
  no phone, their calls are always **simulated**, and each always gives the same test result (TA-F001 Completed,
  TA-F002 no answer / Unresolved, TA-F003 Human Escalation). They never get a WhatsApp or email. Every farmer you add
  with **+ Add farmer** is a **real farmer**: give any Indian mobile (starting 6 to 9) and real calls go to it, only
  with the farmer's consent.
- A `data/state.json` from before ACK-105 is imported once (phones of added farmers, visits, events, outcomes) and renamed
  `state.json.imported`.

## Run it (one command)
```
python mock-trust-ai/run_demo.py
```
Open http://127.0.0.1:8090. This starts Agrythm Connect's event handling on port 8000 and the dashboard on 8090 together.

**See it in the Agrythm Connect dashboard too:** add `--dashboard`
```
python mock-trust-ai/run_demo.py --simulate --dashboard
```
It also starts the Agrythm Connect dashboard on http://127.0.0.1:5174, pointed at this demo (not the hosted backend: the
address and token in `gate0/frontend/.env.local` are overridden for that run). Sign in with the demo login it prints
(port 5173 is the normal dashboard; that login does not work there). The **Farmer Directory** lists the mock's farmers
as cards with the others, tagged **Trust AI**: they are changed in the mock (Trust AI), so Edit and Delete are off
there. Their **Call** button asks which call: weather, visit acknowledgement or advisory (approved only), and asks again
before repeating a call already done. Demo farmers' calls are simulated; real farmers' calls follow the call mode
below. The **Call Logs** page lists every call: weather calls, and visit and advisory calls with their outcome.
- Calls are **real** when `gate0/.env` has `GATE0_TELEPHONY=sarvam_agent` and `SARVAM_VISIT_APP_ID`: the farmer's phone
  rings, from the same number as the weather calls. The header says which mode is on.
- `python mock-trust-ai/run_demo.py --simulate` places no calls at all (also no real weather calls).
- `GATE0_VISIT_TEST_PHONE` in `gate0/.env` sends every call to that one number instead.
- Agrythm Connect keeps its call records in its own local file (`mock-trust-ai/data/connect-demo.db`), never the
  production call tables, and the weather scheduler and call-back line watcher do not run, so nothing else is called or
  changed.
- A real call takes as long as the conversation; the result appears on the timeline about a minute after it ends.

Not the final product: a local workflow to try the advisory calls on real phones.

## Tests
```
python -m pytest -q mock-trust-ai/tests
```

## ACK-121 Demo: Role Panels, FPO Bill Verification & 6h WhatsApp Reminders

Start the local demo server:
```
python mock-trust-ai/run_demo.py --simulate --local-farm-data
```
Open `http://127.0.0.1:8090` and switch roles directly in the header (no login required):
1. **Admin Panel:** View all farmers, assigned agronomists, Connect cases, and FPO bills; view original bill images/transcripts/review history; manage open cases and reassign a farmer to another agronomist (transfers full record, open cases, pending bill reviews, and notifications while keeping closed history).
2. **Agronomist Panel:** View only farmers assigned to the selected agronomist (`Kavya Hegde` or `Vikram Kulkarni`); use the header **notification bell** to jump directly to pending bill reviews or assigned escalations; inspect bill images side-by-side, rewrite/correct items, total, and fulfilment, provide a reason on mismatches or advisory version drift, and click **Approve & Trigger Call**.
3. **FPO Panel:** View only farmers with an approved advisory served by the selected FPO operator (`Basavaraj K`; `TA-F001` has explicit `purchase_quantity` + `purchase_unit`, `TA-F002` has only spray `dose` so it routes to agronomist review, and `TA-F003` starts with no FPO assigned). Upload or capture a photo in **FPO Bill** (above Advisory), pick **Pickup** or **Delivery** (optional date), and click **Save Bill**.

### Reproducible Printed Demo Bill Layout (`TA-F001`)
When testing OCR with Gemini Vision or Tesseract (`tesseract` installed on PATH or via `TESSERACT_CMD`), format printed bills clearly as:
```text
AGRYTHM FPO AGRI STORE
Farmer: Prakash Gowda (TA-F001)
Bill Date: 2026-12-10
Item: Azoxystrobin 23% SC | Qty: 250 ml | Amount: Rs 480.00
Total: Rs 480.00
```
Generate a clean test PNG in Python with Pillow:
```python
from PIL import Image, ImageDraw
img = Image.new("RGB", (900, 360), "white")
ImageDraw.Draw(img).multiline_text((30, 30), (
    "AGRYTHM FPO AGRI STORE\n"
    "Farmer: Prakash Gowda (TA-F001)\n"
    "Bill Date: 2026-12-10\n"
    "Item: Azoxystrobin 23% SC | Qty: 250 ml | Amount: Rs 480.00\n"
    "Total: Rs 480.00"
), fill="black")
img.save("sample_fpo_bill_ta_f001.png")
```
Notes & external dependencies:
- **Cloud OCR via Gemini API (no local install needed):** Add `GEMINI_API_KEY=...` (from Google AI Studio) to `mock-trust-ai/.env` or `gate0/.env` (optional model override `GEMINI_OCR_MODEL=gemini-3.5-flash-lite`). Uploaded FPO bill images are extracted over HTTPS as structured JSON without requiring local Tesseract.
- **OCR fallback:** If neither `GEMINI_API_KEY` nor local `tesseract` is available, or if a bill is handwritten/unreadable/missing fields/mismatched, the bill routes cleanly to `Needs Agronomist Review`, notifies the assigned agronomist to rewrite and trigger the call, and places no farmer call until approved.
- **6h WhatsApp Reminders:** A background check queues at most one stable reminder (`WhatsApp reminder queued · awaiting sender setup`) 6 hours after entering `Needs Agronomist Review`, and skips or cancels it on approval. Live delivery waits for external WhatsApp sender configuration.

## Hosted Agrythm Field connector

Deploy the MCP separately from the dashboard API. Push the server and
`render-mcp.yaml` together. In Render choose New → Blueprint, select this
repository and branch, and enter `render-mcp.yaml` in Blueprint Path.
Review the API origin before deploying. The default is
`https://agrythm-connect.onrender.com`. Do not append /api or use the frontend.
Render generates FIELD_MCP_SECRET. Keep it stable and private. No dashboard
password or Sarvam key belongs on this service.

Use one instance. The Render URL is detected automatically. For a custom domain,
set FIELD_MCP_PUBLIC_URL to its HTTPS origin without /mcp and redeploy.
Check the following paths on the new service before connecting.

- GET /.well-known/oauth-protected-resource/mcp should return 200 JSON with
  the public MCP resource URL.
- GET /.well-known/oauth-authorization-server should return 200 JSON with
  the public issuer.
- GET /mcp without credentials should return 401 with a WWW-Authenticate
  header linking to the public metadata.

In ChatGPT and Claude replace the tunnel URL with the new HTTPS origin plus
/mcp. Choose OAuth and sign in with an Agrythm Connect administrator account.
Verify with list_farmers. Keep the old connector until the new one works.
Sessions live in memory for up to 12 hours and expire on restart or earlier
if the upstream session ends. The free service can sleep. For reliable access,
use an always-on instance and check that the API is awake too.

