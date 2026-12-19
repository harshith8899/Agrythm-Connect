# Farmer consultation: questions on a call, with a monthly plan

**Sprint 2 · 19 Dec 2026 · Harshith · Status: built and tested on the laptop with stand-ins; not pushed, not live**

## Where
Mock Trust AI, button **Consultation** (on a phone: in the bar below). Not in the Agrythm Connect dashboard.

## What happens on a call
| The farmer | Hears | Uses the plan? |
|---|---|---|
| has no plan | what the plans cost | no |
| asks about crops, seeds or planning | Gemini's answer, in the language of the call | once per call |
| asks about pesticides, doses, pests or diseases | "our agronomist will get back to you", and to spray nothing until then | once per call |
| has used up the month | that it is used up, the next bigger plan, and when the new month starts. Gemini is not asked | no |
| asks and Gemini fails | "our agronomist will get back to you" | no |

- Plans: Starter ₹100 for 10 a month, Standard ₹150 for 18, Pro ₹250 for 35. The month runs from the day the plan was given.
- One call counts once, however many questions were asked. Two plots of one farmer share one plan.
- Languages: Kannada, Hindi, Telugu, English. The fixed sentences are drafts until a native speaker has read them.
- Gemini's answer is checked before it is spoken: with an amount of a product or the name of a pesticide it is held back, and the
  agronomist sees it as a draft. Gemini never gets the farmer's name or number.

## Who does what
| | Admin | Agronomist | FPO |
|---|---|---|---|
| Give, change, remove a plan | yes | no | no |
| See questions, transcript, summary, cost | all | own farmers | no |
| Open and download the recording | yes | no | no |
| Answer a question | no | own farmers | no |

A question for the agronomist shows in their bell and list. The people on the escalation list in Agrythm Connect, Settings also get
an email, when escalation emails are on. The agronomist's answer goes to the farmer by email if there is an address; if not, the page
says so and the farmer must be told another way.

## Try it
`python mock-trust-ai/consultation_demo.py`, then http://127.0.0.1:8095. Made-up farmers, sample answers, nothing real is touched.
With `--real-gemini` it asks the real Gemini, using `GEMINI_API_KEY` from `gate0/.env`.

## Before it can go live
1. The owner looks at the local flow and agrees. Then push and pull request: its checks also run the tests on Postgres.
2. Starting the new version makes five new tables in Supabase by itself (`consult_plans`, `consult_subscriptions`,
   `consult_plan_log`, `consultations`, `consult_questions`). Nothing existing is changed.
3. Sarvam: a new agent version with the tool below, chat-tested in four languages.
4. Render: `GATE0_AGENT_TOOL_TOKEN` (the same secret as in Sarvam), `GEMINI_API_KEY`, and last `SARVAM_CONSULTATION_TOOL=on`. Only
   after step 3: an agent that does not know `consult_ref` refuses the call. The farmers already known
   to the incoming line get their reference with the next morning's list.
5. One real call, with the owner's yes.

## The Sarvam tool
- New input variable `consult_ref`, empty by default.
- API tool `ask_consultation`: POST `https://agrythm-connect.onrender.com/api/agent/consultation`, credential Bearer, timeout 25 seconds.
  Body: `consult_ref` = `{{consult_ref}}`; `question` = the farmer's question in their own words (the agent decides); `language` = the
  language of the call (the agent decides). If Sarvam offers the call's interaction id as a variable, send it as `call_id`.
- Prompt: for every farming question that is not about the advisory or today's weather, say "give me a moment", call the tool, and say
  exactly what is in `say`. Never answer from general knowledge. `consult_ref` empty or the tool fails: say the team will get back.

## Known limits
- The live server can need half a minute to wake up; a question in that time gets the "tool failed" sentence.
- Without `call_id`, a farmer who rings again before Sarvam has sent the record of the first call (usually seconds) continues the same
  consultation.
- The transcript and recording come from Sarvam's call records, as for all calls, not from a webhook.
- The cost is an estimate: Google's list price, 90 rupees a dollar (`CONSULT_USD_INR`), and the Sarvam rate from the cost page.
- A plan has no end date and no payment: the admin gives and removes it.

## For developers
`weathercall/consultation.py` (plans, questions, count, routes), `weathercall/consultation_text.py` (sentences, safety checks);
hooks in `service.py`, `visits.py`, `server.py` and `trust_ai_demo/`; page in `panels.js`; tests `test_consultation.py`.
The first draft's `supabase/consultation.sql` was removed: it worked only on Postgres, and all tables are made by the code.
