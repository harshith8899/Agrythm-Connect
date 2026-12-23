# Call safety: checks before a farmer's phone rings

**Sprint 2 · 22 Dec 2026 · Asked by the user · Status: built and tested with simulated calls**

## Why
On 21 Dec a farmer was rung by mistake at 22:20 with another farmer's advisory. It had a dose still to fill in, "[confirmed amount
per barrel]". The new phone number had been typed but was saved 76 seconds after the call went out.

## What it does
- **Blanks:** an advisory with `[amount]`, `____`, `XX`, `??` or `TBD` cannot be approved, and is never called.
- **Unsaved number:** a number changed but not saved stops Approve and Mark visit done.
- **Calling hours:** real calls outside the hours in Settings wait for the next morning. The Call button still rings at any time.
- **Telugu one-way:** a long script is now cut into pieces of about 300 letters for the voice, without a pause and without changing a
  word. In the recordings of 20 and 21 Dec all 4 full Telugu one-way calls were mixed up.

## How to check
On Simulated: approve a custom advisory with `[amount]` in it. It is refused.

## For developers
`call_script.blanks`, `mock_trust_ai.approve_advisory`, `visits.process` and `_why_not`,
`one_way.cut_for_the_voice`, `mock-trust-ai.html` (`unsavedNumber`).
