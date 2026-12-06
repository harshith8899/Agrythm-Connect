# ACK-79 · Visit call: the call details packet and the checks before dialling

**Sprint 1 · 6 Dec 2026 · Harshith · Status: built and tested on branch `feat/ack-79`, not merged to main**

## In one line
Before Agrythm Connect calls a farmer about a field visit, it gathers everything the call needs in one place (the
"packet"), checks it, and only then dials. If something is missing, the call is skipped and the reason is saved. The
call never guesses.

## What the packet holds
- the farmer's name, language and phone (the phone is used only to dial, never shown or logged)
- consent and whether the farmer is active
- the village or district
- the current crop and crop cycle
- the visit: which agronomist and on what date
- the farmer's last 3 calls (weather, visit or advisory) and how they ended

It holds no observations, products or advice, because the visit call does not speak them.

It is read from Trust AI when Trust AI is connected (the mock, in the demo), otherwise from Agrythm Connect's own farmer
tables. Both give the same packet.

## When the call is skipped (the reason is saved)
| Missing or wrong | What happens |
|---|---|
| No consent, inactive farmer, or no phone | Skipped |
| The visit's crop cycle is not the farmer's current one | Skipped |
| Visit date missing, in the future, or more than 7 days old | Skipped (7 days is a setting, `GATE0_VISIT_MAX_AGE_DAYS`) |
| Farmer not found | Skipped, no number in the log |
| Agronomist name missing | Not skipped: the agent says "our agronomist", never a made-up name |

## The same rules as the weather call (Gate 0)
- **Calling hours 05:00 to 22:00: off for now** (user, 6 Dec 2026), to be switched on in production with the setting
  `GATE0_VISIT_CALL_HOURS=on`. Then a visit that comes in at night is called at 05:00, and demo farmers (pretend calls)
  are not held. The Call button always works at any hour, as it does for the weather call (team, 15 Nov).
- **Retries.** No answer, busy, or answered but not confirmed: tried again after 30 minutes, then after 1 hour
  (3 attempts in all). A call that could not be placed: tried once more after 30 minutes. A dropped line: tried again
  after 5 minutes without using up an attempt.
- **No retry** on another day, after 22:00 (once calling hours are on), once the farmer confirmed, or after the farmer reported a problem. A retry
  that could not be placed within 30 minutes of its time is dropped, not placed late.
- **Checked again** before every retry: if consent was withdrawn in between, there is no call.
- Trust AI hears the result **once**, after the last attempt. The WhatsApp message also goes once, after the last attempt.

## What you see on the dashboard
In Call Logs, a visit call that will be tried again shows **Retrying** with the next time, and one held for the morning
shows **In Queue**. Its details panel shows **Call details used**: everything the call was based on and the last 3 calls.

## Tested on 6 Dec 2026 (pretend calls only, no Sarvam)
Visit done for each demo farmer (completed, no answer then retrying, farmer reported a problem), the Call button at
night, a wrong crop cycle, a visit older than 7 days, a visit date in the future, a farmer Trust AI does not know, the
same event sent twice (no second call), and consent withdrawn. Each gave the expected result, and the details panel
shows the packet.

## How to try it
Run `python mock-trust-ai/run_demo.py --dashboard --simulate`, open the mock (http://127.0.0.1:8090), choose a demo
farmer and click **Visit done · call farmer**, then open the call in Agrythm Connect's **Call Logs**
(http://127.0.0.1:5174, login demo / demo123).

## Still open
- **The callback the farmer asks for** is not used for the visit acknowledgement call (Harshith to update the agent).
- **The demo** places visit-call retries every 30 seconds (only those: the full timer also talks to Sarvam).
- **Waking the hosted server:** on Render's free plan, the wake-up timer in Supabase does not know about visit retries
  yet, so a visit retry can be late while the server sleeps.
- **Approval** to merge.

For developers: `backend/weathercall/call_packet.py` (the packet and its checks), `visits.py` (`_packet`, `_why_not`,
`_plan_retry`, `run_due_retries`, `_hold`), `service.py` (`tick_jobs`), `server.py` (Call Logs fields),
`frontend/src/components/CallPacketPanel.jsx`. Tests: `tests/test_call_packet.py`.
