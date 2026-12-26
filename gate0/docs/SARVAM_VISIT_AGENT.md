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
  Connect sends `identity_check=yes` until the farmer has answered `GATE0_IDENTITY_CHECK_CALLS` (2 since 20 Dec 2026) calls of any kind,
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

## Version 12 (9 Dec 2026, ACK-83): did the farmer understand
- prescription: after the last step the agent asks "Did you understand these steps?". Not sure or no: it explains the
  steps once more, slower and in simpler words, with every product, number, unit and timing as approved, and asks again.
  Never a repeat-back of the plan, never a third explanation (the agronomist will call).
- New output variable `understood` (post-call): yes, after_repeat or no; empty when the steps were not read.
- Tested by text chat: Sarvam saved `understood = after_repeat`. Test values reset before the commit.
  Local `gate0/.env`: `SARVAM_VISIT_APP_VERSION=12`.
- Note: Sarvam's own translations of the default intro (used only when the backend sends no opening) add "ji" / "garu"
  in Hindi and Telugu. The backend always sends its own opening, so farmers do not hear it.

## Version 13 (9 Dec 2026): products explained first, call-back time, no false problems
- prescription, FIRST CHECK THE PRODUCTS: in one turn the agent says what the advisory needs (the products only), that
  the farmer can get them at his FPO, and then asks whether he already has them. No: "no problem", when can he get them
  from the FPO, we will call then. If he says during the steps that he does not have them after all, the agent stops the
  steps without pointing out what he said before.
- CALLBACKS: call-back hours are 09:00 to 18:00 (were 05:00 to 22:00), the same as the backend's call window.
- `callback_time` (post-call) is now `YYYY-MM-DD HH:MM` worked out from the call time ("in 10 minutes" at 09:58 is
  10:08); "in N minutes" only if it cannot be worked out. The backend reads both.
- `farmer_issue` (post-call) no longer takes a question that was answered on the call, a call-back request or not
  having the products. On the real call of 9 Dec 09:58 a question about the visit was saved as a problem, which stopped
  the "call me after ten minutes" call back.
- Tested by text chat (Kannada): "It needs Mancozeb 75% WP, which you can get at your FPO. Do you already have it?";
  farmer: no, what did Chetan see, call me after ten minutes. Saved: `procured = no`, `callback_time` ten minutes
  later, `farmer_issue` empty. Test values reset before the commit. Local `gate0/.env`: `SARVAM_VISIT_APP_VERSION=13`.

## Version 14 (9 Dec 2026): call-back hours 8 AM to 8 PM
- CALLBACKS: "Callback hours are 8:00 AM to 8:00 PM. A time of exactly 8:00 PM is allowed." If the farmer asks for a
  time outside them, the agent says we call between 8 in the morning and 8 in the evening and agrees the nearest time
  inside (for example 8:00 AM the next morning instead of 9 PM). Matches the backend's call window (08:00-20:00).
- Committed without a chat test (one sentence changed). Local `gate0/.env`: `SARVAM_VISIT_APP_VERSION=14`.

## Version 16 (10 Dec 2026): no "registered farmers" sentence
When a call detail is missing, the agent now says (in the call language) "Sorry, I am not able to share your crop update right now. Our team will get back to you.", then the goodbye. It never says this number is only for registered farmers (guardrail GR-01). Committed as version 16 (Sarvam had already used 15); set `SARVAM_VISIT_APP_VERSION=16` to use it.

## Version 17 (10 Dec 2026): guardrails knowledge base
- A new Sarvam knowledge base, "agrythm-guardrails-outgoing-v4", holds `docs/sarvam_kb/Agrythm_Guardrails_Outgoing_Calls.md` (guardrails v4, 17 sections). It is bound to the advisory agent next to the existing glossary knowledge base; the glossary knowledge base itself was not changed, so older versions and production are not affected.
- The prompt now tells the agent to search it before answering any question the prescription does not answer (higher dose, substitute, tank mix, repeat spray, other plot, harvest wait, off-topic and so on) and to follow the matching guardrail. The guardrails never allow advice that is not in the prescription.
- Chat test (made-up demo farmer, English): the agent searched the knowledge base and followed GR-14 (asked which other products the shop has) and GR-15 (noted the brands for the team). Without the new prompt line it never searched.
- Seen in the test, still to tune: one reply covered three things in a long turn; on "I don't know yet" the agent said "we will call you tomorrow morning" on a prescription call.
- To update the guardrails later: change the markdown file, upload it to the same knowledge base as a new file and delete the old one; no new agent version is needed for content changes.
- Set `SARVAM_VISIT_APP_VERSION=17` to use it.

## Version 18 (10 Dec 2026): guardrail wording in the prompt
- Someone else answers (GR-04): "I can share this crop update only with <farmer>" as its own turn, nothing shared even if they insist.
- Farmer away at the visit (GR-05), check after spraying "this evening or tomorrow morning" (GR-11), off-topic questions noted for the team (GR-18), dose, repeat spray and other plot questions "noted for <agronomist> to review" (GR-13, GR-16, GR-17).
- Anything that must be said when the call ends goes inside the end-call message; text beside it is lost.
- Chat-tested, see `docs/sarvam_kb/Guardrail_Chat_Tests_10Dec2026.md`. Set `SARVAM_VISIT_APP_VERSION=18`.

## Version 19 (10 Dec 2026): after-spray check call and weather during the call
- New call type `spray_check` (added to `call_type`'s allowed values) and output `sprayed` (yes / no / empty). The call
  asks whether the farmer sprayed and how the crop looks; a problem is noted for the agronomist, no remedy is given.
  The backend sends `spray_check` calls, so production must be on version 19 or later before this backend goes live
  (version 18 refuses the value).
- GR-11: "When will you check on me after spraying? In 2 hours?" -> "We will call you tomorrow morning to ask how the
  spraying went and how the crop looks." Agrythm Connect places that call itself at 08:00 the next morning.
- Weather: the farmer asks about the weather -> "Give me a second, let me check today's weather for your village",
  then the API tool `get_today_weather` (GET `https://agrythm-connect.onrender.com/api/agent/weather?call_ref=...`).
  Nothing comes back -> "Sorry, I could not get today's weather right now. Our team will share it with you." Never a
  guessed figure. New input `call_ref`.
- To switch the weather on (team step, on Render and in the Sarvam console): set `GATE0_AGENT_TOOL_TOKEN` and
  `SARVAM_VISIT_WEATHER_TOOL=on` on Render; in Sarvam store the same token as a credential and choose it (Bearer) on the
  `get_today_weather` tool. Until then the tool fails and the agent says the sorry line.
- Chat-tested on the draft (no paid calls): weather (holding line, then the sorry line, as the endpoint is not live yet),
  GR-11, and a spray check with a burnt-leaf report.

## Version 20 (10 Dec 2026): a proper ending after "bye"
- Found by the user: after the farmer said "bye" the agent went straight to a bare goodbye and the call ended.
- Now the last turn has three parts: a short acknowledgement, what happens next for this farmer (for example "We will
  call you tomorrow morning to ask how the spraying went", or the agreed call-back time), then thanks and goodbye.
- "Bye" before the steps are finished: the agent says there is a little more to share and offers to call back at a
  better time; if the farmer does not want to, "Our team will get back to you to finish the advisory."
- Chat-tested: bye halfway through the steps (offered a call back, 5 PM read back), bye after the steps ("Okay, sure.
  We will call you tomorrow morning to ask how the spraying went. Thank you for your time. Have a good day from
  Agrythm."). Set `SARVAM_VISIT_APP_VERSION=20`.

## Version 21 (10 Dec 2026): ACK-89, what happened in the field
- Advisory call: after the farmer understood, asks when he plans to spray (output `planned_spray_at`, recorded only).
- After-spray check: asks when he sprayed (`spray_time`), the amount per litre, anything mixed in and how he sprayed;
  anything different from the advisory is noted for the agronomist with no new advice (`deviation`). Not sprayed: asks
  why (`barrier`: input_unavailable, labour, weather, money, did_not_understand, other).
- Chat-tested: 5 g instead of 2.5 g plus urea (noted, no blame), not sure of the dose (given 2.5 g as approved), planned
  time asked. Set `SARVAM_VISIT_APP_VERSION=21`.

## Version 22 (10 Dec 2026): one open question in the after-spray check
- User: do not question the farmer item by item. The agent asks once "Can you tell me how you sprayed it?", flags
  anything he says that is not in the advisory (for example urea mixed in), and only for an advisory step he did not
  mention asks "Did you do this step?" (for example "Did you use 2.5 g of Mancozeb per litre of water?"). "When did you
  spray?" only if he did not say it. A step he says he did not do counts as a deviation.
- Chat-tested: urea flagged, dose and evening asked as yes/no, no separate time question after "yesterday evening
  around 5". Set `SARVAM_VISIT_APP_VERSION=22`.

## Version 23 (10 Dec 2026): farmers who cannot say the product names
- User (points 1 to 3 of the discussion): the agent says the names and the farmer only confirms; it never asks
  "which medicine?" and never corrects how he says a name.
- Each product is named with its form the first time, from the formulation code: WP/WG/DF/SP/DP = the powder,
  SL/EC/SC/EW/ME/OD = the liquid, GR/G = the granules ("Mancozeb, the powder, and Imidacloprid, the liquid").
- The farmer's own words ("the white packet", "the liquid one", "manko", a shop brand) are matched only against the
  advisory's products. Unclear with two or more products: "Do you mean Mancozeb, the powder, or Imidacloprid, the
  liquid?" Nothing fits: noted for the agronomist. An amount in his own measure ("one cap") is repeated as said and
  noted for the agronomist, never converted.
- Not built (user's choice): local and brand name lists from the team, asking him to read the packet.
- Chat-tested with two products: "one cap of the medicine" -> the either-or question, "the white packet" -> Mancozeb,
  the cap noted, the skipped liquid asked and noted; the advisory call names both with their forms.
  Set `SARVAM_VISIT_APP_VERSION=23`.

## Version 24 (10 Dec 2026): escalate only what matters
- User: do not escalate every small detail. Only three things are noted for the agronomist (and escalated): a higher
  dose, another product mixed in or used, a crop problem after spraying (output `deviation` or `farmer_issue`).
- Everything else (his own measure such as "one cap", a skipped product or step, another time of day, another
  sprayer) is acknowledged with "Okay" and recorded on the call only (new output `spray_notes`, shown as "Other
  details"); the goodbye does not mention it.
- Chat-tested: one cap, morning, liquid skipped -> no note for the agronomist, plain goodbye; 5 g instead of 2.5 g
  plus urea -> noted for Chetan Dabke. Set `SARVAM_VISIT_APP_VERSION=24`.

## Versions 25 and 26 (11 Dec 2026, ACK-114): incoming calls

The advisory agent answers the Agrythm number. `call_type` inbound (or empty): advisory first, then today's weather, and
anything outside our limits is noted for the team. An empty `farmer_name` is an unknown number: welcomed, question noted,
name, village and crop taken. Version 26 also says "already shared" when today's weather was given before.

The agent's own opening is now "Namaste, thank you for calling Agrythm. How can I help you today?", for callers Agrythm
Connect sent no details for. **So `SARVAM_VISIT_IDENTITY=on` is required:** it makes every call we place carry its own
opening; without it a farmer we call would hear the incoming greeting.

## Version 31 (18 Dec 2026): weather with the call, and all of the advice
- Today's weather now goes with every outgoing call (`place_name`, `temp_min_c`, `temp_max_c`, `wind_kmh`,
  `rain_chance_pct`, `humidity_pct`), as on incoming calls. Asked about the weather, the agent answers at once. It asks
  the server (`get_today_weather`) only when the figures did not come with the call.
- Why: in a test call from the laptop demo the tool asked the live server, which did not know that call; and the live
  server can take half a minute to wake up.
- Asked about tomorrow, it says it has only today's weather, and that tomorrow's comes with the morning update.
- `custom_advisory` (also the one evening call): every plot by its number, what was seen, every step and product with its
  amount, then "you can buy it from your FPO" when the advice says so. All in the script of the call's language.
- Chat-tested in Kannada, no paid calls: two plots, weather in the middle, tomorrow's weather, no weather available.
- Set `SARVAM_VISIT_APP_VERSION=31`. The weather is sent only to version 25 or later (older ones would refuse the call).

## Versions 34 and 35 (18 Dec 2026): safety, never an amount without approved advice
- Found in an incoming-call test: a caller the system did not know was given a made-up dose. The agent had taken it from
  the examples in its instructions and from general knowledge.
- All product and dose examples are removed. New last check before every reply: with no approved advice on the call it
  says no amount, no spray time and no step, and confirms no number the farmer says. With approved advice, only what is
  written there.
- **34 is for calls we make** (greeting `{{call_opening}}`), **35 is for the incoming line** (the incoming greeting).
- Chat-tested in Kannada: an observation call (says what was seen, nothing about spraying), "how many grams, can I use 5?"
  (refused, noted for the agronomist), and advice for two plots (read in full).
- Set `SARVAM_VISIT_APP_VERSION=34`. The incoming line is changed in the Sarvam deployment, not here.
- **The incoming line runs version 35 since 18 Dec 2026** (before: 25). Not yet checked with a real call.

## Versions 36 and 37 (19 Dec 2026): consultation
- New input `consult_ref` and API tool `ask_consultation` (POST `/api/agent/consultation`, no credential: the signed reference is the
  key). For every farming question that the approved advisory does not answer, also about a medicine or an amount, the agent asks our
  server and says the reply word for word. It never answers from general knowledge.
- The reply comes in the language the agent is speaking, so it has nothing to translate. (When a test reply came in another
  language, it translated it and said a wrong price.)
- A known farmer who has no advisory is now asked "How can I help you today?" before the weather is offered.
- With no `consult_ref`, or an unknown number, everything is as in versions 34 and 35.
- **36 is for calls we make, 37 is for the incoming line.** Chat-tested: the reply word for word in Kannada, the plans with their prices,
  a dose question (no dose, also when pressed), the weather (not sent to the tool), the server not answering, an unknown number, and
  the right language asked for in Hindi, Telugu and English. Not yet with a real call.
- To switch on: move the line's deployment to 37, set `SARVAM_VISIT_APP_VERSION=36` and `SARVAM_CONSULTATION_TOOL=on`. To go back: the
  flag off, then 35 and 34.

## Version 38 (20 Dec 2026): the observation call read point by point
- **Used by the calls we make since 20 Dec 2026** (before: 36). The incoming line stays on 37.
- New inputs `call_script` and `call_goodbye`. When the script is there, the agent says all of it word for word, says it all
  again when asked, and ends with that goodbye. When it is empty it sums the observations up, as before.
- The old instruction, "only the main finding in one or two short sentences", is why two farmers heard half of their points
  on 19 Dec 2026.
- Chat-tested in Kannada: the whole script, "you stopped halfway, say it again", a dose question (refused), the goodbye.
- Switched on with `SARVAM_VISIT_APP_VERSION=38` and `SARVAM_CALL_SCRIPT=on`. To go back: 36, and the second one empty.

## Versions 39 and 40 (20 Dec 2026): the agent listens, also at the goodbye
- **39 is for calls we make** (before: 38), **40 is for the incoming line** (before: 37).
- Found on real calls: the goodbye (8 to 10 seconds) was said by `end_interaction` itself, and while that speaks the farmer is
  not heard any more. Most farmers say something just then.
- Now the goodbye is a normal, short turn. The line closes, with one word, only after the farmer's own last "okay" or "bye".
  Anything else he says reopens the talk. Before the goodbye the agent asks once whether there is anything else.
- New section LISTENING: his words come first at every moment; an unclear sound is never taken as yes or goodbye.
- Silence: "Can you hear me? If there is anything you want to say or ask, please tell me." after 7 s, and the call ends after 16 s.
- Chat-tested in Kannada. Stopping in the middle of a sentence can only be checked on a real call.
- To go back: `SARVAM_VISIT_APP_VERSION=38`, deployment to 37.

## Version 41 (20 Dec 2026): one-way calls only
- Used only for a custom advisory marked One-way in Mock Trust AI: `SARVAM_ONE_WAY_APP_VERSION=41`. Never for the incoming line.
- The greeting (`call_opening`) is the approved text and nothing else (`weathercall/one_way.py`). It cannot be
  interrupted. After it the agent only closes the call; a question or problem he still tells is noted for the team.
- Silence: "Thank you." after 4 s, then the call ends. New input `call_style` (one_way), only in this version.
- Chat-tested in Kannada, 6 of 6 closed at once, no dose given when asked. Not yet checked on a real call.

## Version 42 (20 Dec 2026): a custom advisory word for word
- For calls we make, replaces 39. To go back: `SARVAM_VISIT_APP_VERSION=39`.
- A custom advisory written in the language of the call is said exactly as the agronomist approved it: same words, order and
  numbering. Only advice in another language, or the one call for several plots, is still told in the agent's words.
- Chat-tested in Kannada: twice word for word, all of it again on request, a complete script with numbering 1, 3.
- Connect never rewrites an approved advisory. Typed in another language than the farmer's, it needs a translation that the
  agronomist reads before approving (Mock Trust AI); without one it is never played one-way.

## Versions 43 and 44 (20 Dec 2026): honest about what it knows
- **43 is for calls we make** (before: 42), **44 is for the incoming line** (before: 40).
- Found on a real call: the approved advice said "today" a day late. The farmer asked to check it, and the agent said "I
  checked, it shows today". It had checked nothing.
- Never "I checked" or "it shows" unless a tool said so in that turn. A farmer who says a date, crop or detail is wrong is not
  contradicted: it is noted for the team. Asked again, the agent stays gentle.
- The goodbye of a custom advisory promises a call back only when something was noted.
- Chat-tested in Kannada with the same dispute. Pressed a second time it once said "my information shows today", and noted it.
- To go back: `SARVAM_VISIT_APP_VERSION=42`, deployment to 40.

## Versions 45 and 46 (23 Dec 2026): product advisory
- **45 is for calls we make** (before: 43), **46 is for the incoming line** (before: 44). Live since 23 Dec 2026.
- Tried on a copy, `Product-adv-7b38995c-cd58` ("Product advisory test"), by text chat in English, Kannada and Telugu. Not yet on a real call.
- **Not bought yet:** the steps are read anyway, then it asks once when he will have the products. `procured = no` with
  `understood = yes` completes the call.
- **Each product:** the name as written ("Farm Root Triplex", since 24 Dec 2026), the dose per litre, the dose for a 200-litre barrel, how, when; then the
  mixing order. The dose for a 15-litre tank only when he asks or uses a tank. It never works out an amount or translates a name.
- "As per the advised schedule" is said in place of a dose; asked how much, it has no amount and notes the question.
- Changing the incoming greeting translates it again in all languages. The Hindi one then said "Agridam": the old text was put back.
- To go back: `SARVAM_VISIT_APP_VERSION=43`, deployment to 44.
- **"Sticker":** a word that is not in the advisory is never taken for one of the products. It names them and asks which one.
  One general rule was not enough: it also stands in LAST CHECK BEFORE EVERY REPLY (points 3 and 4).
- **"Did you understand?"** once in the whole call. Not understood: that part is explained once more, without asking again.

## One-way player (20 Dec 2026): an agent of its own, replaces version 41
- Agent `Agrythm-one-9bd024b7-da42`. Render: `SARVAM_ONE_WAY_APP_ID=Agrythm-one-9bd024b7-da42`,
  `SARVAM_ONE_WAY_APP_VERSIONS=12`. Both are needed, else one-way goes two-way.
- Why: version 41 said the whole text as one greeting. Sarvam gives a greeting to the voice in one piece (584 and 622 letters in
  the traces of 20 Dec), and the voice mixed up and skipped sentences. The transcript did not show it: it holds what was sent.
- A silence message is cut into sentences by Sarvam (at about 200 letters) and said without a pause. So the greeting is only the
  first sentence (`one_way.parts`) and the one silence message (`part_2`) is all the rest: one pause, of 3 to 4 s, the shortest
  Sarvam allows. The call ends after another 3 s of silence.
- If a loud sound counts as the farmer speaking, the rest is said at once as the end message. No language switching, no advice,
  voice at normal speed.
- First live set (one version per number of parts, up to 6 parts with 3 s between each): 4,5,6,9,8, then 12,13,14,10,11. The user
  found the pauses too many. Versions 1, 2, 3, 15 and 16 are tests with a made-up text inside: never use them.
- The one-way agent copy "One-way parts test" (`One-way-par-ea28c1ad-533d`) is not used and can be deleted.

## Draft of 23 Dec 2026: "when will you do it?" and "did you do it?" (not committed, not live)
- New input `ask_when` (`yes` / `no`, custom advisories): asks once on which day he will do it.
- `planned_spray_at` is now also filled on custom advisories, and on a spray_check call when he has not done it yet.
- spray_check: "apply" or "do" instead of "spray" for drip products and custom advice; asks for the new day when it is not done.
- "We will call you tomorrow morning" is now "We will call you after that": the wait is a setting, so no day or hour is named.
- `planned_spray_at`: morning = 08:00, afternoon = 14:00, evening = 17:00, night = 19:00; only the date when he gave no time.
- To switch on: commit the draft, set `SARVAM_VISIT_APP_VERSION` to it and `SARVAM_VISIT_FOLLOWUP=on`. An older version refuses a call with
  `ask_when`, so set both together. To go back: version 45, and the second one empty.

## Draft of 23 Dec 2026 (night): recommendation call (tried on a copy, not live)
- Tried by text chat in Kannada, Telugu, Hindi and English on the copy `Recommendat-56c2752e-1f24` ("Recommendation test"). No real call yet.
- No new input. When `prescription_text` begins with "Recommended products:", the section RECOMMENDATION is used: one turn with every
  product (dose per litre and per 200 litre barrel), how to use them and the mixing order once, then "Did you understand?", when he will
  do it, "Anything else?". It does not ask whether he has the products, nor whether there is anything for the team.
- Numbers are always written in digits, for every call: on the real call of 23 Dec the Kannada word for 200 (ಇನ್ನೂರು) came out as "still"
  (ಇನ್ನೂ), so the barrel dose could not be understood.
- "Only when he asks about a tank:" holds the doses for a 15-litre tank.
- **Testing by chat:** the chat uses the agent's own greeting, which is the incoming one ("thank you for calling"), and then the agent acts
  as if the farmer called us. Give the test copy the opening of an outgoing call first.
- **No gaps:** all products or points in one turn, never one per turn, and no line breaks (each one is spoken as a separate piece of audio).
- To switch on: put the same changes on the calling agent, commit, and set `SARVAM_VISIT_APP_VERSION` to that version. An older version reads
  the text as a normal advisory, so nothing breaks in between. To go back: version 47.

## Draft of 24 Dec 2026: the approved product script (version 49, tried by chat on the copy in Kannada, Telugu and Hindi)
- `prescription_text` of a recommendation is now "Recommended products: Script: <approved words> Only when he asks about a tank: ...".
  The agent says one sentence (recommended, and approved by the agronomist), then the words after "Script:" exactly, then "Did you understand?".
- Units are full words on every call ("200 grams", never "200 g"). Voice pace stays 1.15 (user, 24 Dec 2026).
- Order when it goes live: first the new agent version (it still understands the text without "Script:"), then
  `SARVAM_VISIT_APP_VERSION`, then the code. To go back: the code first, then version 48.

## Draft of 24 Dec 2026 (afternoon): each product a piece of its own for the voice (tried by chat on the copy)
- Real call, 24 Dec 12:14, version 49: the agent's text was the approved script word for word, but after one or two products the farmer
  heard wrong words. All 5 products (about 1000 letters) went to the voice in one piece: Sarvam cuts at "1. ", "?", "!" or "।", never at a
  full stop, and the script says "first, second" instead of "1. 2.".
- The code now ends each product of the script with "।" (`one_way.script_for_the_voice`). Version 49 turns it back into a full stop, so
  the agent needs the new instructions too: LAST CHECK rule 6 and RECOMMENDATION point 0, copy "।" as "।".
- Chat: every product had its cut in all 6 Kannada and Telugu answers; in 3 of them every sentence had one, which is safe as well.
- To switch on: the new agent version, `SARVAM_VISIT_APP_VERSION`, then the code. To go back: version 49.

## Draft of 24 Dec 2026 (evening): shorter script, said once (tried by chat on the copy)
- Real call, 24 Dec 14:01, version 50: the voice was right. After "Did you understand?" and the farmer's yes, the agent read all products
  a second time, because nothing said that the script is said one time only. Now LAST CHECK rule 6 and RECOMMENDATION point 0 say so:
  after his yes the next words are "when will you use them". The whole list again only when he asks for it.
- The script has the use and the mixing order once, before the first product of a tank, then only name and amounts: 5 products in about
  440 letters instead of 960. Fixed sentences from the code; Gemini only translates a note, a day or a dose typed in words.
- Names: "Farm Root Triplex" (brand, technical name), as on the calls of 21 Dec, no "of". The use ("Foliar Spray", "Fertigation in drip")
  stays as in the Excel file and is never translated, unless it is a longer sentence (more than 4 words).
- The products are points: "1. Dhanuka Decide, ...", "2. ...". Call Logs shows each point on its own line.
- Language: on that call a Telugu call's 3.5-second answer ("I am Ravi Kumar Solanki") was written in Gujarati (the recogniser was 70% sure),
  although only Hindi, Kannada, Telugu and English are allowed. `speech_to_text_config.min_audio_duration_for_language_lid` = 5: a shorter
  answer should be written in the call's language. Sarvam does not describe the setting, so check it in the trace of the next real call.
  To be set on the live agent together with the prompt.
- "What is foliar spray?", "say it in Telugu": the agent gives the meaning in one sentence in his language (mix in water and spray on the
  leaves; through the drip pipes to the roots; to the soil), then goes on. If he does not follow English, the list is said once more with
  the use explained; names and amounts stay the same. Tried in Telugu, Kannada and Hindi. After a meaning it sometimes still asks
  "did you understand?" once more: harmless.
- He asks for another language ("speak in Hindi"): one short reply in that language first (LAST CHECK rule 6a), then the script in it. The
  agent only copies and read the Telugu text in a Hindi talk, so the code sends the same script in the other three languages as
  `call_script`. Inside `prescription_text` it kept the agent from switching at all, because that text stands in the prompt many times.
  Not sent when the script has a note, a coming day or a correction by hand: then the agent may still read the original language.
- To switch on: the new agent version, `SARVAM_VISIT_APP_VERSION`, then the code. To go back: the code, then version 50.


## Version 52, live 24 Dec 2026 (evening): nothing is said twice
- Real calls, 24 Dec 16:56 and 17:02, version 51: with 5 products in Kannada the agent read the whole list after every answer, even after
  "understood". Replayed by chat on the copy: the same, every time. Other wording of the rule changed nothing.
- Cause (most likely): `{{prescription_text}}` stood in the prompt 34 times. Filled with a long Kannada script the prompt is too long, and the
  agent no longer sees what it said before. With 2 copies the fault was gone at once, with the same rules.
- **Keep it that way: `{{prescription_text}}` may stand in the prompt only twice**, in NO DETAILS, NO ADVICE and in LAST CHECK. Everywhere else
  write "the approved advice". Try changes with 5 products in Kannada, not with a short Telugu list.
- LAST CHECK rule 6 is now only for the first time the list is said; rule 10 says what comes after it; rule 11: "anything else?" is asked once
  per call, later answers end with "Thank you."
- Check call: only the product names, never "liquid", "powder" or "granules" (the agent had guessed them).
- Tried by chat: recommendation (Kannada, Telugu, Kannada to Hindi), check call done and not done, custom advisory, visit call, unknown caller.
  Not tried: `fpo_ready`, and a real call.
- To go back: `SARVAM_VISIT_APP_VERSION` 51. The code does not change.

## Version 53, live 24 Dec 2026 (night): long custom advice keeps its "।"

- Real call, 24 Dec 2026: the approved text was said right in the transcript, but reached the voice as one piece and the last product names came out wrong.
- The code (`one_way.advice_for_the_voice`) turns some full stops of a long custom advice into "।", which is not spoken. Version 52 changed them back to "." in 1 of 3 chat tests,
  so the prompt now says to keep them (WORD FOR WORD section, and rule 6b of the last check, which also repeats that the greeting in the text is left out).
- Prompt sha `0b2743897cd1aa78`. To go back: the code, then `SARVAM_VISIT_APP_VERSION` 52.

## 26 Dec 2026: packet names (no new agent version yet, not tried by chat)
- A product in the product list (Mock Trust AI, Product names) is sent with its packet name, in the approved script in the letters of
  the script's language. Without one nothing changes.
- `prescription_text` then ends with "Only when he asks for the technical name: Decide is Dhanuka Etofenprox + Diafenthurion." Before the first
  real call: try by chat that version 53 does not read this line out by itself and does answer with it when he asks.
- The long advisory (not a recommendation) uses the packet name in English letters.
