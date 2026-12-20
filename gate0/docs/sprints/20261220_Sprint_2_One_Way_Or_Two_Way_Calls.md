# One-way or two-way calls

**Sprint 2 · 20 Dec 2026 · Asked by the CEO and the user · Status: built and tested, not checked on a real call yet**

## What it is
Settings, Calls: **Conversation on calls**.
- **Two-way** (default): the agent talks with the farmer, as before.
- **One-way**: the agent plays the whole message and ends the call. It says who the message is for and that he can ring the
  same number to ask something. There the agent does listen.

| Call | One-way possible |
|---|---|
| Observation, plain advisory, products ready | Yes |
| Advisory with a product dose, after-spray check | No, always two-way (safety) |
| Weather, and farmers who ring us | Not changed by the switch |

## What to know
- The result says "the whole message was played. Whether the farmer understood it is not known".
- If he hangs up early, he is called again as usual.
- If the message cannot be written, that call goes two-way.

## How to check
Switch to One-way, use Simulated in Mock Trust AI, mark a visit done: Call Logs shows the message, marked "one-way call".

## For developers
`weathercall/one_way.py`, `visits.py` (`_one_way_message`), `app_settings.py` (`conversation`), `SettingsView.jsx`, tests
`test_one_way.py`, setting `SARVAM_ONE_WAY_APP_VERSION`, agent version 41.
