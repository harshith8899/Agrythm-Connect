# One-way or two-way calls

**Sprint 2 · 20 Dec 2026 · Asked by the CEO and the user · Status: built and tested, the new version not checked on a real call yet**

## What it is
Mock Trust AI, Custom advisory: a choice above the text box, for that advisory only.
- **Two-way** (default): the agent greets, says your words and answers questions.
- **One-way**: exactly the text in the box is played and the call ends. Nothing is added, so write the greeting and the
  goodbye too.

Every other call is two-way. The old switch in Settings, "Conversation on calls", is gone.

## What to know
- The text is never polished or translated. It is played in the language it was written in, also when the farmer speaks another.
- The farmer is not listened to. Whatever the farmer says, the script goes on and the call ends; nothing they say is kept.
- Any script can be approved, also with products and amounts: the agronomist wrote and approved it.
- With one time set for all the day's calls, a one-way advisory is its own call. It is never joined with another plot.
- There is one pause of 3 to 4 seconds, after the first sentence. All the rest is said without a pause.
- The result says "it lasted long enough to play the whole message. Whether the farmer understood it is not known".
- If the farmer hangs up early, they are called again as usual.

## How to check
Switch to Simulated, write a custom advisory, choose One-way, approve: Call Logs shows only your text, marked "one-way call".

## For developers
`weathercall/one_way.py`, `visits.py` (`process`, `_run_evening`), `mock_trust_ai.py` (`approve_advisory`), column
`advisories.one_way` (replaces `full_script`), `mock-trust-ai.html`, tests `test_one_way.py`, settings
`SARVAM_ONE_WAY_APP_ID` and `SARVAM_ONE_WAY_APP_VERSIONS` (the one-way player, see SARVAM_VISIT_AGENT.md).
