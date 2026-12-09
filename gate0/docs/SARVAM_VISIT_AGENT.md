# Sarvam advisory agent (call 01: field visit acknowledgement)

Connect uses two Sarvam voice agents (team decision, 3 Dec 2026):
1. **Weather** (`Agrythm connect - Weather info`): weather calls and the call-back line. Unchanged.
2. **Advisory** (`Agrythm connect - Advisory calls`, app id `Agrythm-con-342cced9-b26f`, committed version 2): all
   advisory-loop calls of a crop cycle. `call_type` says which call it is: `visit_acknowledgement` (call 01) and `prescription`
   (reads the approved prescription) are in the prompt today. Calls 02 to 04 are added to this same agent as new call types and output variables.

Created 3 Dec 2026 in Connect's Sarvam workspace with the same voices, languages and pause settings as the weather agent,
and tested by text chat (visit message, no advice, honest 'automated call' answer, farmer issue noted, callback confirmed).
Not yet tested on a real phone call. The intro and prompt wording in Kannada, Hindi and Telugu still needs native review.

## Settings
In `gate0/.env`: `SARVAM_VISIT_APP_ID=Agrythm-con-342cced9-b26f`, `SARVAM_VISIT_APP_VERSION=9` (8 Dec 2026), `SARVAM_VISIT_OBSERVATIONS=on`, `SARVAM_VISIT_IDENTITY=on`, and
`GATE0_VISIT_TEST_PHONE=<your own number>` while testing. Real calls also need `GATE0_TELEPHONY=sarvam_agent` and the
usual `SARVAM_*` settings (same phone connection as the weather agent). Without `SARVAM_VISIT_APP_ID` visit calls are simulated.
After editing the agent in Sarvam, commit a new version and update `SARVAM_VISIT_APP_VERSION`.

## Input variables
| Variable | Example | From |
|---|---|---|
| `farmer_name` | Ravi Kumar Patil | Trust AI context |
| `agronomist_name` | Chetan Dabke | the visit event (or the context's agronomist) |
| `crop_name` | Ginger | Trust AI crop cycle |
| `village_name` | Halbarga | Trust AI location |
| `call_type` | visit_acknowledgement or prescription | Connect, from the Trust AI event type |
| `prescription_text` | 1. Mancozeb 75% WP; 2.5 grams per litre of water; ... | Connect, built from Trust AI's approved prescription (prescription calls only) |
| `now_text` | Thursday, 3 December 2026, 11:05 AM | Connect, to judge a callback time |

The language is set per call (`initial_language_name`) from the farmer's language in Trust AI.

## Output variables
| Variable | Values |
|---|---|
| `call_summary` | One or two English sentences on what happened. No phone numbers. |
| `acknowledged` | `yes`, `no` or `no_response` |
| `farmer_issue` | Anything the farmer reports about the crop or field, in their words translated to English; empty if none |
| `callback_time` | A time the farmer asked to be called back (HH:MM, 24 h); empty if none |

Connect sorts the call into one of four outcomes: a farmer issue goes to a person (Human Escalation), a callback time or no clear acknowledgement is Follow-up Required, acknowledged is Completed (next: approve the prescription), and an unanswered call is Unresolved.

## Prompt
The live prompt is in the Sarvam agent (sections: FIRST CHECK, ROLE AND IDENTITY, HOW YOU SPEAK, WHAT YOU KNOW, CALL TYPE visit_acknowledgement, CALLBACK REQUESTS, SILENCE, STRICT LIMITS, CLOSING). Opening line: "Namaste, I am calling from Agrythm about your {{crop_name}} field. Am I speaking with {{farmer_name}}?" (kept generic so all call types share it). The first draft, for reference:
```
You are calling {{farmer_name}}, a farmer in {{village_name}}, on behalf of Agrythm. Speak only in the call's language, simply and warmly.

Purpose: tell the farmer that {{agronomist_name}} visited their {{crop_name}} field today, that their advisory and
prescription are being prepared, and that they will get an update soon. Then make sure they understood.

Flow
1. Greet the farmer by name. Say you are calling from Agrythm about today's field visit. Ask if it is a good time.
   If not, ask when to call back, note the time, thank them and end.
2. Say: {{agronomist_name}} visited your {{crop_name}} field today. Based on the visit, your advisory and prescription
   are being prepared. You will get an update soon.
3. Ask if they understood. Repeat once, more simply, if not.
4. Ask if there is anything about the crop or field they want the team to know. If they say something, repeat it back
   briefly and say the team will look into it. Do not diagnose or advise.
5. Thank them and say goodbye before ending.

Rules
- Do not say you are an AI in the opening. Never claim to be a human. If the farmer sincerely asks, say honestly that
  this is an automated call from Agrythm.
- Give no advice: no chemicals, doses, sprays, fertiliser, irrigation or weather. Say the prescription will come soon.
- Do not ask for or repeat phone numbers, bank details or any ID.
- Do not promise a date or time for the prescription.
- Keep the call short (about one minute) unless the farmer is reporting a problem.

Output variables at the end of the call
- call_summary: one or two English sentences.
- acknowledged: yes / no / no_response.
- farmer_issue: what the farmer reported, in English, or empty.
- callback_time: HH:MM (24 h) if they asked to be called later, or empty.
```

## Not built yet
- Retries and callbacks for visit calls (today: one attempt; Follow-up Required is written back to Trust AI).
- A visit-calls page in the Connect dashboard (the data is at `GET /api/visit-calls`).
- Calls 02 to 04 of the advisory loop.

## Prescription call (version 2, 3 Dec 2026)
Trigger: Trust AI sends `prescription_approved` (with `prescription_id`). Connect checks that Trust AI's current
prescription for the farmer has that id and status `approved`, builds `prescription_text` (numbered items: product;
dose; method; timing; then 'Also:' notes) and calls with `call_type=prescription`. The agent reads each item exactly,
pauses after each, repeats on request with the same words and numbers, and refuses any change, substitute or extra
advice. Tested by text chat; a real phone test is next. Outcome next step: 'Prescription understood: next, inputs to the
farmer and the spray plan'.

## Version 3 (8 Dec 2026): products-ready call and the procurement check (ACK-118)
New input variables (add them to the agent, all text): `bill_amount` (rupees, digits), `fulfilment_text` (for example
"Ready to pick up at the FPO on 2026-12-08" or "Will be delivered to the farm on 2026-12-09"). Connect sends them only
with `call_type=fpo_ready`; `prescription_text` is also sent with that call so the agent can name the products.
New output variables: `procured` (`yes`, `no` or empty) and `procure_date` (when the farmer will have or collect the
products: `YYYY-MM-DD HH:MM`, `YYYY-MM-DD` or `HH:MM`; empty if he gives no time).

Prompt sections to add (tone for every section: warm, like a friend who wants to help, short sentences; never "I don't
know": acknowledge, give the reason, say who will follow up):
```
CALL TYPE fpo_ready (the products are ready at the FPO)
1. Greet {{farmer_name}} by name and ask if it is a good time.
2. Say the products for the advisory from {{agronomist_name}} are ready. Name only the products from
   {{prescription_text}} (not doses or steps).
3. Say the bill is {{bill_amount}} rupees, and: {{fulfilment_text}}.
4. Ask when he will collect them (or when he will be at the farm for delivery). Put the answer in procure_date as
   YYYY-MM-DD HH:MM (today is {{now_text}}). If he is not sure, leave it empty and say we will call tomorrow morning.
5. Say we will call him then to explain how to use them. Do not give doses or spraying steps in this call.
6. Price questions, discounts or a different product: say you will pass it to the team and they will get back to him.

CALL TYPE prescription: FIRST CHECK THE PRODUCTS (before reading anything)
1. Ask kindly whether he already has the products: name them from {{prescription_text}}.
2. If yes: procured = yes. Read the advisory exactly as before.
3. If no or not all: procured = no. Do not read the steps. Say "No problem at all." Ask when he expects to have them
   and put it in procure_date (YYYY-MM-DD HH:MM; today is {{now_text}}). Say we will call him then to explain the
   steps. Never scold or push.
4. If he reports a crop problem, note it in farmer_issue as before.
```
After adding: commit a new agent version, then set `SARVAM_VISIT_APP_VERSION` to it in `gate0/.env`. Until then a
`fpo_ready` call fails (the agent does not know `bill_amount`), and the procurement answers come back empty (an empty
`procured` is treated as "has the products", the old behaviour).

### Done: committed as agent version 8 (8 Dec 2026)
Versions 3 to 7 (6 Dec) and an uncommitted draft (7 Dec) had been added by the team through the Sarvam tools. The draft
added four optional localized inputs for call 01 (`visit_opening`, `visit_message`, `visit_confirmation`,
`visit_feedback`) and the `observations_text` part. Nothing was dropped: the ACK-118 parts were added on top of that
draft and it was committed as **version 8** (Sarvam then opens an empty draft numbered 9). Changes made on top:
- `call_type` now allows `fpo_ready`; new inputs `bill_amount`, `fulfilment_text`; new outputs `procured`, `procure_date`
  (`procure_date` is the agreed call-back time if one was settled, else when the farmer will have the products).
- The four `visit_*` inputs are optional (Agrythm Connect does not send them yet). When they are empty the agent uses the
  normal greeting and says the visit message in its own simple words, instead of ending the call as "registered farmers only".
- The draft both said "say the observations" and "withhold the observations"; now it shares only `observations_text`.
- New sections: CALL TYPE fpo_ready, and FIRST CHECK THE PRODUCTS inside CALL TYPE prescription.

Tested by text chat on 8 Dec: products-ready call (bill, pickup, kind answer to a discount request, no dose given);
prescription call where the farmer has only one product (no steps read, "no problem at all", `procured=no`,
`procure_date=2026-12-09 09:00`); visit call with empty `visit_*` inputs (visit message given, no hang-up). Not yet
tested on a real phone call. `gate0/.env` now uses `SARVAM_VISIT_APP_VERSION=8` and `SARVAM_VISIT_OBSERVATIONS=on`.

## Version 9 (8 Dec 2026): ask who it is only on the first calls
- Intro (spoken by Sarvam, translated for every language): "Namaste, we are calling from Agrythm." The agent then
  waits for the farmer's hello.
- New inputs `identity_check` (yes/no) and `call_topic` (for example "the advisory for your ginger crop"). Agrythm
  Connect sends `identity_check=yes` until the farmer has answered `GATE0_IDENTITY_CHECK_CALLS` (3) calls of any kind,
  then `no`, and sends both only with `SARVAM_VISIT_IDENTITY=on`.
- yes: "Am I speaking with <farmer>?" (a second time only if the answer is unclear), then "Do you have a few minutes to
  talk about <call_topic>?". no: never asks who it is; the first question is "Do you have a few minutes to talk about
  <call_topic>?", and nothing about the crop is said until the farmer answers. The advisory call no longer asks again
  "is this a good time".
- Tested by text chat on 8 Dec: with `no` the agent went straight to the few-minutes question, then the products check
  and the steps; with `yes` it asked once who it is, then the few-minutes question. The first wording was not strong
  enough (it still asked who it is with `no`); the rule now names the value for the call and gives an example.
- `gate0/.env`: `SARVAM_VISIT_APP_VERSION=9`, `SARVAM_VISIT_IDENTITY=on`. Not yet tested on a real phone call. The weather
  agent is unchanged: it still asks who it is on every call.

## Version 10 (9 Dec 2026): no "ji", observations summarised, product purpose, no date
Committed as **version 10** of "Agrythm connect - Advisory calls", after the user's test of the demo.
- ROLE AND LANGUAGE: the farmer's name only when asking who it is; never "ji", "garu", "avare", "saheb" or any other
  honorific after any name.
- visit_acknowledgement: a SHORT SUMMARY of `observations_text` in the agent's own words (one or two sentences, the main
  finding, no exact percentages or positions unless asked, nothing the notes do not say). Never read out word for word.
- prescription and fpo_ready: if the farmer asks what a product is for, the agent answers only from
  `observations_text` ("Chetan Dabke chose it for the brown spots seen on the lower leaves at the visit"), never other
  uses, crops or pests. With no observations: the question is noted and the agronomist will explain.
  The backend now sends `observations_text` on these calls too (when `SARVAM_VISIT_OBSERVATIONS=on`).
- fpo_ready: never a date or day for when the products are ready; the backend's `fulfilment_text` is now "You can
  collect them at the FPO" or "It will be delivered to your farm".
- Tested by text chat on the draft: visit (summary given, no "ji"), prescription ("what is Mancozeb for?" answered from
  the notes; a tomato question kept within the advisory), fpo_ready (asked for a date: "whenever it suits you"). Test
  values reset before the commit. Local `gate0/.env`: `SARVAM_VISIT_APP_VERSION=10`.

## Version 11 (9 Dec 2026): one opening like the weather call, observations first
Committed as **version 11**, after the user's first real call on version 10. That call had the observations but never
said them, and the opening took three turns ("Namaste, we are calling from Agrythm." alone, then "Am I speaking with
Ramu?", then "Do you have some time ...?").
- **The opening is now set per call by the backend** (`weathercall/call_openings.py`), in the farmer's language, and
  sent as the call's `initial_bot_message` (the `_opening` value is taken out of the variables by `SarvamDialler`).
  One sentence says who is calling and what about, and ends with one question:
  "Namaste, I am Chetan Dabke's assistant from Agrythm, calling about the visit to your ginger field. Am I speaking with
  Ramu?" on a farmer's first answered calls, "... Do you have a few minutes?" later. Hindi, Kannada and Telugu wording
  is a draft until a native speaker reviews it.
- GREETING AND IDENTITY: the opening has already asked its question; never ask "do you have time" again. After a yes
  the agent thanks the farmer in a few words and starts the message in the same turn.
- visit_acknowledgement: the first turn after the opening gives the visit and the summary of the observations
  together; the next turn says the advisory is being prepared and asks if there is anything to tell the team. It no
  longer asks separately whether the visit happened.
- The agent's own intro (used only if no opening is sent) is now "Namaste, I am calling from Agrythm about your crop.
  Am I speaking with {{farmer_name}}?", so a greeting never stands alone.
- Tested by text chat (identity yes and no): "Thank you. Chetan Dabke visited your ginger field and saw that some
  leaves have dried up, because the plants are getting less water." Then the advisory and the team question. Test
  values reset before the commit. Local `gate0/.env`: `SARVAM_VISIT_APP_VERSION=11`.
- The incoming-call openings of the weather line (`inbound_openings.py`) no longer add "ji", "avare" or "garu".
