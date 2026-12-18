# Delete farmers and call logs, and simpler call details

**Sprint 2 · 18 Dec 2026 · Harshith · Status: built and tested on the branch `feat/weather-call-details-simpler`, not merged yet**

## Delete farmers (Mock Trust AI)
- Admin, Overview: tick one or more farmers (or all) and press **Delete farmers**. It asks first.
- On a farmer's own page: **Delete farmer**. Demo farmers can be deleted too and do not come back.
- The farm details and the advisory are deleted for good. That farmer's waiting calls are cancelled, so nobody deleted is rung.
- A farmer has one record per plot. Deleting one plot leaves the calls for the other plots.
- Calls already made stay in Call Logs. Delete those separately.

## Delete call logs
- Agrythm Connect, Call Logs: **Delete logs**, click the calls (or choose all shown), then Delete. Also inside a call's details.
- Mock Trust AI: open a finished call on the farmer's page, then **Delete this call log**.
- Deleted for good: the conversation, the summary, what the farmer said, and an open follow-up of that call.
- Kept but not shown: that the call was made, its day, length and result. This way the farmer is not rung twice on one day, and the cost page stays right.
- A call still waiting or on the phone cannot be deleted. Cancel it first.
- A farmer's request to stop calls is never removed. It still waits for a person.
- Only a signed-in administrator can delete.
- The audio at Sarvam is not deleted there. Agrythm Connect no longer plays it.

## Call details
- The Assign button is gone. The owner is shown only, and is changed in Mock Trust AI.
- The weather shows only on a call where the agent told it, also on an advisory call where the farmer asked.
- Not answered, or the agent could not get the weather: no weather is shown.

## For developers
`weathercall/call_log_delete.py`, `weathercall/weather_said.py`, `visits.cancel_for_farmer`, `POST /api/calls/delete`, `trust_ai_demo/server.py` (`/api/farmers/remove`), tests `test_call_log_delete.py`, `test_weather_said.py`, `mock-trust-ai/tests/test_mock_trust_ai.py`.
