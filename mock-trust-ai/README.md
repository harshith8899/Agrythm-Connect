# Mock Trust AI

A stand-in for the Trust AI application, with three made-up demo farmers. It lets us build and tune call 01
(field visit acknowledgement) before the real Trust AI API is given. It is not part of the product: when the real API
arrives, Connect's `TRUST_AI_BASE_URL` points there and this folder is dropped.

## What it shows
For each demo farmer: land record (village, survey number), farm (acres, land type, soil, GPS), weather at the farm
(Open-Meteo, best_match model, or the farm's own weather station), crop status (crop, variety, establishment method,
planned and actual planting date), basal inputs (DAP, Urea, Potash, FYM), seed treatment, sprays and irrigation.

## The flow
1. **Visit done · call farmer**: records the visit and sends a signed `visit_completed` event to Connect. Connect reads
   the farmer from the mock, checks consent and crop cycle, and calls them with the Sarvam **Advisory** agent: who
   visited, and that the advisory is being prepared.
2. **Send advisory call**: each farmer has a demo scenario and an approved demo prescription. The button sends a signed
   `prescription_approved` event; Connect calls the farmer with the same agent, which reads out that prescription
   exactly and checks it was understood. Nothing is read out unless the prescription is approved.
3. Connect writes the outcome back; it shows on the farmer's timeline (Completed, Follow-up Required, Human Escalation
   or Unresolved, with the next step).

## Farmers and data
- **+ Add farmer**: name, village, district, phone, call language and consent. Their other records start as a copy of
  the default demo data; the village is looked up on Open-Meteo for the weather card.
- **Own data**: switches one farmer from the default demo data to values you type (language, village, crop, agronomist,
  farm and crop details). Empty fields keep the default. **Back to default data** switches back; your values are kept.
- Phones, added farmers and own data live in `mock-trust-ai/data/` (git ignores it).

## Run it (one command)
```
python mock-trust-ai/run_demo.py
```
Open http://127.0.0.1:8090. This starts Connect's event handling on port 8000 and the dashboard on 8090 together.
- Calls are **real** when `gate0/.env` has `GATE0_TELEPHONY=sarvam_agent` and `SARVAM_VISIT_APP_ID`: the farmer's phone
  rings, from the same number as the weather calls. The header says which mode is on.
- `python mock-trust-ai/run_demo.py --simulate` places no calls.
- `GATE0_VISIT_TEST_PHONE` in `gate0/.env` sends every call to that one number instead.
- Connect uses its own local database file (`mock-trust-ai/data/connect-demo.db`), never production Supabase, and the
  weather scheduler and call-back line watcher do not run, so nothing else is called or changed.
- A real call takes as long as the conversation; the result appears on the timeline about a minute after it ends.

Not the final product: a local workflow to try the advisory calls on real phones.

## Tests
```
python -m pytest -q mock-trust-ai/tests
```
