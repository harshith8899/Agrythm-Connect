# Farmer consultation: questions on a call, with a monthly plan

**Sprint 2 · 19 Dec 2026 · Harshith · Status: the page is live; on calls not switched on yet**

## Where
Agrythm Connect dashboard, menu **Consultation** (on a phone: **Advice** in the bar below). It shows real farmers and real calls only.

## What happens on a call
The farmer rings Agrythm Connect, or we ring them. They are greeted as today and say what they need. When it is a farming question,
the agent asks our server, which checks the plan and says what to answer.

| The farmer | Hears | Uses the plan? |
|---|---|---|
| has no plan | what a plan is for, and the three plans with their prices. No request is kept | no |
| asks about crops, seeds or planning | Gemini's answer, in the language of the call | once per call |
| asks about pesticides, doses, pests or diseases | "our agronomist will get back to you", and to spray nothing until then | once per call |
| has used up the month | that it is used up, the next bigger plan, and when the new month starts. Gemini is not asked | no |
| asks and Gemini fails | "our agronomist will get back to you" | no |

- Plans: Starter ₹100 for 10 a month, Standard ₹150 for 18, Pro ₹250 for 35. The month runs from the day the plan was given.
- One call counts once, however many questions were asked. One phone number is one person: two plots share one plan.
- Languages: Kannada, Hindi, Telugu, English. The fixed sentences are drafts until a native speaker has read them.
- Gemini's answer is checked before it is spoken: with an amount of a chemical or fertiliser, or the name of a pesticide, it is held
  back and the agronomist sees it as a draft. Gemini never gets the farmer's name or number.

## Who does what
Everyone signed in sees the questions, gives, changes and removes plans (who did it is kept), and can enter the agronomist's answer,
with the agronomist's name. Only administrators open recordings on this page. Questions for the agronomist wait on the page; the people on the
escalation list in Settings also get an email, when escalation emails are on.

A plan is given only to a farmer who can use it. Without a phone number, without call consent, after asking us to stop the calls, or
while inactive, the phone line does not serve the farmer. For an inactive farmer the page offers "Make active and give plan".

## Before farmers can use it
1. Done (pull request 102). Starting the new version made five new tables in Supabase by itself (`consult_plans`,
   `consult_subscriptions`, `consult_plan_log`, `consultations`, `consult_questions`). Nothing existing is changed.
2. Done: agent versions 36 (calls we make) and 37 (incoming line), see `SARVAM_VISIT_AGENT.md`. The line has to be moved to 37.
3. Render: `GATE0_AGENT_TOOL_TOKEN` and `GEMINI_API_KEY` (both set), then `SARVAM_VISIT_APP_VERSION=36`, and last `SARVAM_CONSULTATION_TOOL=on`. Only
   after step 2: an agent that does not know `consult_ref` refuses the call. The incoming line then gets the full list of
   farmers again by itself, and a farmer who is given a plan is sent to the line at once.
4. One real call, with the owner's yes. Until all is set, the page says what is missing.

## The Sarvam tool
- New input variable `consult_ref`, empty by default.
- API tool `ask_consultation`: POST `https://agrythm-connect.onrender.com/api/agent/consultation`, no credential, timeout 25 seconds.
  The signed `consult_ref` is the key: only our server can make it, for one farmer, good for two days.
  Body: `consult_ref` = `{{consult_ref}}`; `question` = the farmer's question in their own words (the agent decides); `language` = the
  language of the call (the agent decides). If Sarvam offers the call's interaction id as a variable, send it as `call_id`.
- Prompt: for every farming question that is not about the advisory or today's weather, say "give me a moment", call the tool, and say
  exactly what is in `say`. Never answer from general knowledge. `consult_ref` empty or the tool fails: say the team will get back.

## Known limits
- The agronomist's written answer reaches the farmer only by email, and most farmers have none. The page says "not sent" then, and
  somebody must ring the farmer.
- Gemini's advice can differ a little from one time to the next (seed quantity for onion did in our test). An agronomist should read
  the first weeks' answers on the page.
- The live server can need half a minute to wake up; a question in that time gets the "tool failed" sentence.
- The first real call (19 Dec, 15:42) got no answer: Gemini's fast model was busy and the second model, `gemini-3.5-flash`, took longer
  than our 9 seconds (15 to 40 when measured). Now the second is `gemini-3.1-flash-lite`, with 3 tries of 5 seconds. The Gemini key we
  measured with is on Google's free plan: 15 questions a minute, and Google may use the questions to improve its products. Before many
  farmers use this, turn on billing for it. An open question ("I have 10 acres, what can I grow?") is now answered with 2 or 3 crops
  also when the soil and water are not known, and "red gram" is no longer taken for an amount in grams.
- Without `call_id`, a farmer who rings again before Sarvam has sent the record of the first call (usually seconds) continues the same
  consultation.
- The cost is an estimate: Google's list price, 90 rupees a dollar (`CONSULT_USD_INR`), and the Sarvam rate from the cost page.
- A plan has no end date and no payment: the administrator gives and removes it.

## For developers
`weathercall/consultation.py` (plans, questions, count, routes), `weathercall/consultation_text.py` (sentences, safety checks);
hooks in `service.py`, `visits.py`, `server.py`; `ConsultationView.jsx`, `ConsultationDrawer.jsx`; tests `test_consultation.py`.
The first draft's `supabase/consultation.sql` was removed: it worked only on Postgres, and all tables are made by the code.
