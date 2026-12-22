# Call safety: checks before a farmer's phone rings

**Sprint 2 · 22 Dec 2026 · Asked by the user · Status: built and tested with simulated calls**

## Why
On 21 Dec a farmer was rung by mistake at 22:20 with another farmer's advisory. It had a dose still to fill in, "[confirmed amount
per barrel]". The new phone number had been typed but was saved 76 seconds after the call went out.

## What it does
- **Blanks:** an advisory with `[amount]`, `____`, `XX`, `??` or `TBD` cannot be approved, and is never called.
- **Who is rung:** before a real call, Approve shows the name, the last 4 digits, the language, one-way or two-way and how the script
  begins. It points out when an English script greets another name.
- **Unsaved number:** a number changed but not saved stops Approve and Mark visit done.
- **Calling hours:** real calls outside the hours in Settings wait for the next morning. The Call button still rings at any time.
- **Telugu one-way:** held, choose Two-way. In the recordings all 4 full Telugu one-way calls were mixed up.

## How to check
On Simulated: approve a custom advisory with `[amount]` in it, then one for a Telugu farmer as One-way. Both are refused.

## For developers
`call_script.blanks`, `mock_trust_ai.approve_advisory`, `visits.process` and `_why_not`, `call_switch.status` (hours),
`mock-trust-ai.html` (`unsavedNumber`, `sureToCall`).
