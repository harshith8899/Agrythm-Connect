# ACK-105 · Test farmers and an "Add farmer" form (in the Trust AI stand-in)

**Sprint 1 · 4 Dec 2026 · Harshith · Status: done, pushed to the branch (PR #87), not merged to main**

## In one line
The Trust AI stand-in ("mock", http://127.0.0.1:8090) keeps its farmers in Agrythm Connect's farmer tables, and
staff can add or edit farmers there.

## What you can do in the mock
- **See 3 demo farmers** (Ravi Kumar Patil, Shankrappa Gowda, Lakshmi Devi). They are **test farmers: calls to them
  are only pretend**, no phone rings. Each one gives a different result so every case can be tried:
  - Ravi Kumar Patil: **Completed** (the farmer understood);
  - Shankrappa Gowda: **Unresolved** (nobody answered);
  - Lakshmi Devi: **Human Escalation** (the farmer reports a problem).
- **Add a farmer:** name, village, phone, language, "agreed to calls". A farmer you add is a **real farmer**: calls
  to them are real (any Indian mobile number). They are only called if "agreed to calls" is ticked.
- **Edit a farmer:** crop, farm, language and more.
- **Mark a field visit done:** Agrythm Connect calls the farmer to say the agronomist visited.
- **Write and approve an advisory**, then **send the advisory call**. A changed advisory must be approved again.

## How to try it
Run `python mock-trust-ai/run_demo.py --dashboard` and open http://127.0.0.1:8090.

## What is left
- Nothing for this task. It becomes the real Trust AI later.

For developers: `mock-trust-ai/mock_trust_ai.py`, `server.py`, `static/index.html`, `demo_data.json` (the demo
farmers and their test results), `tests/test_mock_trust_ai.py`.
