# Agrythm Connect: full project guide (handoff)

Written 7 Dec 2026 so work can continue in another tool (Antigravity) and come back. Read this first, then the
`CLAUDE.md` of the folder you work in, then `gate0/docs/DECISIONS.md` (every rule and who decided it).

## 1. What Agrythm Connect is
An AI voice agent that phones farmers in their language (Kannada, Hindi, Telugu, English) and a dashboard for the team.
- **Gate 0 (done, live):** every morning, one weather call per consented farmer.
- **Gate 1 (now, Sprints 1 to 4):** calls driven by Trust AI (Agrythm's agronomy app): after a field visit, after an
  advisory (prescription) is approved, later the FPO bill, spray time and a +2 hour check.
- The voice never claims to be human, but the opening does not announce it is an AI (team, 2 Nov 2026).
- Scope set by the user: calls only, no human calling the farmer. "Needs Attention" is a dashboard flag for the team.

People: Harshith (backend and workflow), Neha (states, guardrails, SMS, pronunciation), Sai Charitharth Reddy (CTO,
reviews), Chetan (agronomist, workflow ideas, message templates). GINSERV is the incubator partner (MSG91 credits).

## 2. Repository map
| Folder | What | Tests |
|---|---|---|
| `Pilot/` | Old text-only prototype. Never change it. | `cd Pilot && python -m pytest -q` (184) |
| `gate0/backend/weathercall/` | The real backend (Python). Everything below is here. | `cd gate0/backend && python -m pytest -q` (571 + 9 skipped) |
| `gate0/frontend/` | React + Vite dashboard (Call Logs, Farmer Directory, Cost Analytics, System Status). | `npx vite build` |
| `gate0/docs/` | Decisions, setup guides, sprint task logs (`sprints/`). | |
| `mock-trust-ai/` | A stand-in for Trust AI with made-up farmers, to build calls until the real Trust AI API exists. Live copy: code in `gate0/backend/trust_ai_demo/`, switched on with `MOCK_TRUST_AI=on`. | `python -m pytest -q mock-trust-ai/tests` (19) |
| `final-product/` | Placeholder. No code yet. | |

`gate0/backend/index.js`, `routes/`, `services/` and `gate0/weathercall/` are old leftovers; the active code is
`gate0/backend/weathercall/`.

## 3. How the backend is built
**Ports and adapters.** `contracts.py`, `ports.py`, `engine.py`, `script.py`, `config.py` are the core and never import an
adapter, a database or a provider SDK (a test enforces it). Everything external is an adapter in `adapters/`:
- `sarvam_agent.py`, `sarvam_campaign.py`, `dialers.py`: Sarvam voice calls (one call, or a campaign of many).
- `trust_ai_http.py`: reads a farmer's context from Trust AI and writes call outcomes back (`to_context` is the only
  place that knows Trust AI's field names).
- `farm_data.py`, `farm_data_reader.py`: Agrythm Connect's own farmer tables in Supabase (ACK-104/106).
- `open_meteo.py`, `weatherapi.py`: weather. `meta_whatsapp.py`, `msg91_whatsapp.py`: WhatsApp. `mailer.py`: email.

Main modules:
- `service.py` (`DashboardService`): the weather call: daily send, retries, callbacks, alerts (`dash_alerts`), the tick
  that runs every few seconds (`tick_jobs` lets other parts hook in).
- `visits.py` (`VisitCalls`): Trust AI calls: signed webhook events, the call, outcome, retries, write-back.
- `call_packet.py`: the call details packet and its checks (ACK-79).
- `call_states.py`, `state_machine.py`: Neha's 14-state machine (ACK-76). `advisory_guardrail.py`: Neha's guardrail (ACK-81).
- `server.py`: the HTTP API the dashboard uses. `db.py`: outcomes (ACK-75).

Two Sarvam agents (team, 3 Dec): **Weather** (`Agrythm connect - Weather info`) and **Advisory**
(`Agrythm connect - Advisory calls`, version 2) for every Trust AI call; `call_type` tells the agent which call it is.
**Sarvam refuses a call that sends a variable the agent does not declare.** Declared inputs of the advisory agent:
`farmer_name, agronomist_name, crop_name, village_name, call_type, now_text, prescription_text`. Outputs:
`call_summary, acknowledged, farmer_issue, callback_time`. (See `docs/SARVAM_VISIT_AGENT.md`.)

## 4. The calls, step by step
### Weather call (Gate 0)
Farmers from a CSV or the farmer tables; only consented, active farmers with a phone; once a day. Open-Meteo weather for
the village. Retries: not picked up, busy, or not confirmed → after 30 min, then 1 hour (3 attempts); provider failure
once after 30 min; network drop after 5 min (not counted, twice). No retry on another day; a retry missed by more than
30 min is dropped. A callback the farmer asks for is placed once at that time (05:00 to 22:00).

### Visit acknowledgement and advisory calls (Gate 1, Trust AI)
1. Trust AI sends a signed event (`visit_completed` or `prescription_approved`) to `POST /api/trust-ai/events`
   (HMAC-SHA256, shared secret). Duplicates are ignored. FPO events (`bill_ready`, `handover_confirmed`) are only
   stored in `fpo_events` (no call yet).
2. **Packet (ACK-79):** the farmer, crop cycle and visit are read once (Trust AI, or the farmer tables when Trust AI is
   not set) into one packet: name, language, consent, active, place, crop and cycle, agronomist, visit id and date,
   **observations**, the last 3 calls, the approved prescription for an advisory. Saved with the call (never the phone)
   and shown in the call details ("Call details used").
3. **Checks:**
   - Wrong data, skipped at once: farmer not found, a different farmer returned, no consent, inactive, wrong crop cycle,
     visit older than 7 days or in the future, phone not a 10-digit mobile, a prescription that is not the current one.
   - **No observations, no visit call, at once** (Sai and the user, 7 Dec): the agronomist types observations at Visit
     done and never later, so there are two cases only.
   - Missing data that may still arrive (Trust AI not answering, no phone, visit date missing, prescription not
     approved yet): checked again every 30 min for up to **4 hours** from the event (`GATE0_VISIT_DATA_WAIT_HOURS`).
     Still missing: **Needs Attention**, with an alert in Trust AI (the outcome) and in Agrythm Connect (System Status).
   - A missing agronomist name is not a skip: the agent says "our agronomist".
4. **When (ACK-80):** one button in Trust AI, Visit done. The acknowledgement call is planned 4 hours later
   (`GATE0_VISIT_CALL_DELAY_HOURS`), between 08:00 and 20:00 (later: 08:00 next morning). If the advisory is approved
   before then, it is skipped (the advisory call tells the farmer). The advisory call and the Call button are never delayed.
   **FPO and procurement (ACK-118):** approving an advisory tells the FPO and Agrythm Connect waits for it
   12 hours after the approval (ACK-83, `GATE0_ADVISORY_FPO_WAIT`; in practice the next morning at 08:00). The FPO's Products ready (`bill_ready`) calls the farmer with the bill; the
   advisory call always asks first whether he has the products (not yet → called again when he will; 3 times → a person).
   All planned calls, retries and call backs stay inside `GATE0_CALL_WINDOW` (default 08:00-20:00, user 9 Dec): a later time
   moves to 08:00 the next day. A call due at exactly 20:00 is still placed and may run past 20:00: the window limits
   when we dial, not how long the farmer talks. A farmer who asks to be called back ("in 10 minutes", "at 4 pm") is called again then,
   up to 2 times per call; after that it is Follow-up Required.
5. **Call:** the same retry rules as the weather call. Calling hours (05:00 to 22:00) are **off until production**
   (`GATE0_VISIT_CALL_HOURS=on`); Sai asked for a window (about 09:00 to 18:00), still to be agreed (ACK-80). The
   Call button in the Farmer Directory places a call at any hour (id `AC-...`).
6. **Outcome (4 standard ones, ACK-75):** Completed, Follow-up Required, Human Escalation, Unresolved. Written back to
   Trust AI once, after the last attempt. WhatsApp message after the last attempt (when set up).
7. **Cancel:** any call waiting in the queue can be cancelled from its details or all at once from the header ("Cancel
   queue"). Calls on the phone and booked callbacks are not touched.

Demo farmers (TA-F001 to TA-F003 in the mock) are always simulated with a fixed result: completed, no answer then
retrying, farmer reports a problem.

## 5. Running it
**Tests:** see section 2. Run all three suites before every commit.

**Careful:** the backend reads `gate0/.env`, which points at **production Supabase and live Sarvam**. Running it locally
in real mode places real calls that cost credits. Test with the mock or a simulated run.

**The mock demo (what the team uses):**
```
cd mock-trust-ai
python .\run_demo.py --dashboard --simulate     # no real calls
python .\run_demo.py --dashboard                # real calls for farmers you add (demo farmers stay simulated)
```
Mock Trust AI: http://127.0.0.1:8090. Agrythm Connect API: 127.0.0.1:8000. Dashboard: http://127.0.0.1:5174 (the login is
printed at start). Port 5173 is the normal dashboard, which shows production. Add `--local-farm-data` to keep the mock's
farmers in a local file instead of Supabase. For a short missing-data wait in a demo:
`$env:GATE0_VISIT_DATA_WAIT_HOURS = '0.05'` (3 minutes) before starting.

**Hosting:** API on Render (`render.yaml`, free plan with a wake-up timer from Supabase, see `docs/TRIGGER.md`),
dashboard on Cloudflare Pages behind Cloudflare Access, database Supabase (Mumbai). GitHub Actions run the tests first.
Only one API instance may run the scheduler (else farmers are called twice). See `docs/DEPLOY.md`.

## 6. Settings (names only; values live in `gate0/.env`, never in git)
Sarvam: `SARVAM_API_KEY`, org/workspace/app ids, `SARVAM_VISIT_APP_ID`, `SARVAM_VISIT_APP_VERSION`, `GATE0_TELEPHONY`
(`sarvam_agent` for real calls). Trust AI: `TRUST_AI_BASE_URL`, `TRUST_AI_TOKEN`, `TRUST_AI_WEBHOOK_SECRET`. Database:
`GATE0_DATABASE_URL`. Testing: `GATE0_VISIT_TEST_PHONE` (every visit call goes to this number).
ACK-79: `GATE0_VISIT_MAX_AGE_DAYS` (7), `GATE0_VISIT_DATA_WAIT_HOURS` (4), `GATE0_VISIT_CALL_HOURS` (off),
`GATE0_VISIT_CALL_DELAY_HOURS` (4, ACK-80), `SARVAM_VISIT_OBSERVATIONS` (off: turn on only after adding `observations_text` to the Sarvam advisory agent).
ACK-118 (8 Dec): `GATE0_ADVISORY_FPO_WAIT` (12 hours since 9 Dec; "morning" still works), `GATE0_PROCURE_MAX_CHECKS` (3), `GATE0_CALL_WINDOW` (08:00-20:00),
`GATE0_MAIL_TEST_TO` (test emails go only here; the Agrythm account). Who-is-it check: `GATE0_IDENTITY_CHECK_CALLS` (3),
`SARVAM_VISIT_IDENTITY` (on with advisory agent version 9 or later), `SARVAM_WEATHER_IDENTITY` (on only with
`SARVAM_APP_VERSION=24` or later). Agent versions now (9 Dec 2026): advisory 14 (`SARVAM_VISIT_APP_VERSION=14`: understanding check, products and FPO explained before asking, call-back time as a date and time, call-back hours 8 AM to 8 PM), weather 25 (v24 plus no "ji").

## 7. Where the work stands (7 Dec 2026, end of Sprint 1)
Branches (never commit to `main`; one `feat/` branch per change; merge only with the user's approval):
- `feat/mock-trust-ai`: mock Trust AI, ACK-74 webhook, Neha's ACK-76/81. Pushed.
- `feat/ack-79`: call packet, checks, retries, the Sarvam variable fix, observations rule, 4-hour wait, alerts.
- `feat/cancel-call-queue`: built on `feat/ack-79` plus Cancel.
- `feat/ack-80`: built on `feat/cancel-call-queue` plus the event planner.
- `feat/ack-118` (Sprint 2): built on `feat/ack-80` plus the FPO trigger and the procurement check. Merging this one brings all four.
Check `git log origin/<branch>..<branch>` to see what is not pushed yet.

Jira (agrythm.atlassian.net, project ACK). Sprint 1: ACK-74, 75, 76, 81, 104, 105, 106 done; ACK-79 in progress (ready
to test with Sai); ACK-80 (event planner) built on `feat/ack-80`, to test with Sai;
ACK-82 (Neha) testing; ACK-108 (incoming calls) to do. ACK-116 and ACK-117 are covered by ACK-79 and can be closed.

Open items:
- Test ACK-79 with Sai: `gate0/docs/sprints/20261207_Sprint_1_ACK_79_Test_Plan_For_Sai.md`.
- Done 8 Dec: `observations_text` is in the advisory agent (version 8 and later) and `SARVAM_VISIT_OBSERVATIONS=on`.
- `feat/ack-118-email` (on `feat/ack-118`): emails after visit, advisory and products-ready calls until SMS; transcripts of
  simulated calls; the who-is-it check on first calls only. Weather agent 24 is committed but not in use until
  `SARVAM_APP_VERSION=25` and `SARVAM_WEATHER_IDENTITY=on` are set together (Render, after a real test call).
- Restart any running demo after pulling, so it runs the new code.
- Tell Neha about lines that touch her work: the escalation hint and `route_to_awaiting_human` guard in `visits.py`, one
  line each in `CallDetailDrawer.jsx` and `Header.jsx`, observations added to her test setup in `test_call_states.py`.
- Sprint 2 planning (Sai reviews item by item). Draft list, each item separate with one owner: one call process for
  every call type; message picker (which message today); approved advice entry (ACK-111); advisory call with
  teach-back (ACK-83); farmer questions in the call (ACK-92); WhatsApp and SMS set-up (ACK-71, 72); after-call messages
  (ACK-112, 113); incoming calls (ACK-108, 114); agent speech standard (ACK-103, 107, 109); release (ACK-115).

## 8. How the team works (follow these)
- **Sai's rules:** one call process for all call types (only the message changes, never a new state flow); every
  feature needs a functional reason ("nice to have" is not built; each call costs about Rs 3 a minute); Jira items are
  MECE (no overlap, together complete), one owner each, a visible output each; think through the "what if" cases.
- **Neha's tasks are hers** (ACK-72, 75, 76, 81, 82, 103): align with her work, never redo it; say so when a change
  touches her lines.
- Tests first, small commits, a short plain-language doc per task in `gate0/docs/sprints/` named
  `YYYYMMDD_Sprint_N_KEY_Name` (also in Drive: Agrythm_Connect_Final_Product / Sprints / Sprint_1), and a row in
  `DECISIONS.md` for every rule.
- No farmer data, phone numbers or keys in git, logs or chat. Write "Agrythm Connect", never just "Connect".
- Do not use Sarvam credits for testing without asking.

## 9. Lessons learned
- Sending Sarvam an undeclared variable makes every call fail with HTTPError before ringing (happened 7 Dec with
  `visit_date`). A test now pins the exact variables sent.
- A running demo keeps the code it started with: restart it after changes.
- The real-mode demo uses ports 8000/8090/5174; a second demo needs other ports.
