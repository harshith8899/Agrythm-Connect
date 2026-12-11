# ACK-118 · FPO trigger and call, and the procurement check of the advisory call

**Sprint 2 · 8 to 9 Dec 2026 · Harshith · Branch `feat/ack-118-email`, pull request #88 to main open (not merged)**

## What was agreed (8 Dec 2026)
After the advisory is approved, the products have to reach the farmer before the advice is useful. Two ways:

- **(A) The FPO marks the products ready.** The FPO gets the approved prescription, prepares the products and presses
  **Products ready** with the bill. Agrythm Connect calls the farmer: "your products are ready, the bill is ₹X, pick
  up at the FPO / delivery on DATE", and asks when he will collect them.
- **(B) The FPO does not press it** (it forgot, or the farmer buys elsewhere: the FPO step is optional, Sai 8 Dec).
  Agrythm Connect does not wait for ever: the next morning it calls the farmer anyway.

In both ways **the advisory call first asks whether the farmer has the products** (guardrail GR-07). This follows Sai's
8 Dec rule: check procurement before giving the advice.
- **Yes** → the approved advisory is read, word for word (GR-08).
- **Not yet** → no advice now. The agent asks when he will have them, and Agrythm Connect calls again then (GR-09).
  If he gives no time, it calls again the next morning.
- **Still not after 3 calls** → a person is asked to help (Needs Attention, alert), and the calls stop (GR-10).

## How it works
1. The agronomist presses **Approve** in Trust AI. The first approval of a version tells the FPO (the order appears on
   the FPO page) and sends `prescription_approved` to Agrythm Connect. Approving again sends nothing.
2. Agrythm Connect waits for the FPO until the **next morning** at the start of the call window (setting
   `GATE0_ADVISORY_FPO_WAIT`: `morning`, a number of hours, or `0` for no wait). The call shows **In Queue** meanwhile.
3. **FPO presses Products ready** (bill amount, pickup or delivery, date) → a `bill_ready` event → the
   **products-ready call** to the farmer, inside the call window. The time the farmer gives to collect moves the
   advisory call to then.
4. The **advisory call** goes at the end of the wait (or at the farmer's time) and starts with the procurement check.
5. Calls are placed only inside the **call window**, 09:00 to 18:00 by default (setting `GATE0_CALL_WINDOW`, for
   example `06:00-21:00`, as asked on 7 Dec: timings as settings, not fixed). This window also applies to the visit
   acknowledgement call (ACK-80).

Not changed: the **Call** button in the Farmer Directory reads the advisory at once (no FPO wait). Unanswered calls are
retried by the usual rules.

## For the Sarvam advisory agent
New input variables: `bill_amount`, `fulfilment_text` (products-ready call only). New outputs: `procured` (yes/no),
`procure_date` (when the farmer will have or collect the products: `YYYY-MM-DD`, `YYYY-MM-DD HH:MM` or `HH:MM`).
`call_type` gets a new value, `fpo_ready`. The prompt text is in `gate0/docs/SARVAM_VISIT_AGENT.md`.

## The mock (Trust AI)
- **Approve** now tells the FPO and sends the advisory (the separate "Send advisory call" button is gone).
- A new **FPO page** button in the header: each approved advisory, its products, and a form for the bill, pickup or
  delivery and date, with **Products ready**.

## Tested on 8 Dec 2026 (simulated calls, no Sarvam)
- 14 new tests in `gate0/backend/tests/test_fpo_calls.py`, 3 new mock tests. All suites pass: gate0 595 (+9 skipped),
  mock 22, Pilot 184.
- Live in the test demo, with every wait at 3 minutes:
  - Ravi, path A: approve → FPO **Products ready** (₹1250, pickup) → products-ready call → advisory call → *Completed*.
  - Lakshmi, path B: approve, no FPO action → advisory call at the end of the wait. Its result is the demo farmer's
    fixed test result, "farmer reports a problem" → *Human Escalation*.

## Still open
- The FPO is told on the mock page only. A WhatsApp message to the FPO (MoM 8 Dec) comes with the WhatsApp set-up (ACK-71).
- Sai's 8 Dec note that calls should go before 9:30 AM or the evening before: possible with `GATE0_CALL_WINDOW`, to
  agree the exact window.
- The guardrails sheet: "Coverage Summary" shows #REF! errors and counts 18 although 19 guardrails are listed.

## Added 8 Dec 2026 (evening): written messages by email, and transcripts of simulated calls
- **Email until SMS.** After a visit, advisory or products-ready call, the written message goes by WhatsApp when that is
  set up, and otherwise (or when WhatsApp fails) by email. While testing it goes only to `GATE0_MAIL_TEST_TO`; for real
  farmers it goes to the email in the farmer tables. A test phone without a test address never emails the farmer. The
  products-ready message gives the bill and pickup or delivery, no doses. Each message shows in the dashboard's message
  log as sent, skipped (with the reason) or failed. Demo farmers TA-F001 to TA-F003 get no message, as before.
- **Transcripts of simulated calls.** A simulated call now writes a short scripted conversation from the call's own
  details (farmer, crop, observations, the advisory steps, the bill), marked "(simulated call)", and the Agrythm Connect
  dashboard shows it in the call's details. Real calls show Sarvam's transcript as before.
- Tests: `tests/test_visit_messages_email.py` (10) and `tests/test_simulated_transcripts.py` (6). All suites pass:
  gate0 611 (+9 skipped), mock 22, Pilot 184; the frontend builds.
- When SMS is set up, it replaces email in the same place (`DashboardService.send_whatsapp_once`).

## Added 8 Dec 2026 (late): ask who it is only on the first calls
- Asking "Am I speaking with ...?" on every call frustrates the farmer. Now it is asked only until the farmer has
  answered 3 calls of any kind (weather, visit, advisory, products ready; setting `GATE0_IDENTITY_CHECK_CALLS`).
  After that the call opens with "Namaste, we are calling from Agrythm. Do you have a few minutes to talk about
  <the visit to your ginger field / the advisory for your ginger crop / the products for your ginger crop>?" and waits
  for the farmer to answer before giving the message, so we know he is listening.
- The call gets two new details for this: `identity_check` (yes/no) and `call_topic`. Simulated calls use them now
  (the dashboard transcript shows both openings). The real Sarvam agents get them only after the agents declare them and
  `SARVAM_VISIT_IDENTITY=on` is set, because Sarvam refuses a call with an undeclared detail.
- Also: with no collection time on the products-ready call, the advisory call now moves to the next morning (it went
  minutes later before). The dashboard's message badge shows only a message that really went, and how.
- Test emails now go to the Agrythm account (`GATE0_MAIL_TEST_TO` in `gate0/.env`).
- Weather calls follow the same rule (weather agent version 24): one shared count of answered calls across weather,
  visit, advisory and products-ready calls (`DashboardService.confirmed_calls`), sent with `SARVAM_WEATHER_IDENTITY=on`.
  Details in `gate0/docs/AGENT_PROMPT_EDITS.md`.

## Added 9 Dec 2026: fixes after the user's test
- **No "ji".** No call adds "ji" (or "avare", "garu") after anyone's name. The name is said once, when asking who it is.
  Advisory agent version 10 and weather agent version 25; simulated transcripts too.
- **No collection date.** The products-ready call and message say only "You can collect them at the FPO" or "It will be
  delivered to your farm". The FPO's date is not a promise we can make, so it is never said.
- **Observations are summarised.** On the visit call the agent gives the main finding in one or two short sentences in
  its own words, not the agronomist's note read out.
- **"What is this product for?"** The visit's observations now also go with the advisory and products-ready calls. The
  agent answers only from them ("Chetan Dabke chose it for the brown spots seen on the lower leaves at the visit") and
  never explains other uses, crops or pests. Without observations it says the question is noted and the agronomist
  will explain.
- **Call Logs.** A visit call that was not needed because the advisory came first is no longer listed (it was never a
  call). A call still waiting (in queue, retrying, on the phone) shows no outcome instead of "Unresolved".
- Tests: `tests/test_call_log_rows.py` (4), new cases in `test_simulated_transcripts.py` and `test_call_packet.py`.
  All suites pass: gate0 630 (+9 skipped), mock 22, Pilot 184; the frontend builds.
- Local `gate0/.env` now points at advisory agent 10 and weather agent 25. Production is unchanged until Render's
  settings are changed.
- **Later on 9 Dec, after the first real call:** the observations were not spoken and the opening took three turns.
  Now the backend builds one opening per call in the farmer's language, like the weather call ("Namaste, I am Chetan
  Dabke's assistant from Agrythm, calling about the visit to your ginger field. Am I speaking with Ramu?", or "Do you
  have a few minutes?" from the 4th answered call), and the agent goes straight into the message, observations first.
  Advisory agent version 11. Tests: openings per language without honorifics, the opening sent as the greeting and not
  as a variable. gate0 632 (+9 skipped).
