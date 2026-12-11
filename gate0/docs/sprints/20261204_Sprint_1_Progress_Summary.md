# Sprint 1 · Progress so far (Harshith) · 4 Dec 2026

## The big picture
1. **Trust AI** (for now a stand-in we built, "the mock") holds the farmers, their farms, crops, visits and advisories.
2. When an agronomist **finishes a field visit** or **approves an advisory**, Trust AI tells Agrythm Connect.
3. **Agrythm Connect calls the farmer** (the voice agent), and sends the result back to Trust AI.
4. Staff see everything in **Agrythm Connect's dashboard**: the farmers (Farmer Directory) and every call (Call Logs),
   and can also call a farmer by hand.
5. Later, the farmer also gets the information **in writing on WhatsApp** (ready, paused for now).

## Tasks
All the work is pushed to the branch `feat/mock-trust-ai` (pull request #87). **Nothing is merged to main yet.**

| Task | What it gave us | Status |
|---|---|---|
| ACK-104 Farmer details storage | 6 tables for farmers, farms, crops, inputs, visits, advisories | Done |
| ACK-105 Test farmers + Add farmer form | 3 demo farmers (pretend calls, 3 different results) and real farmers you add | Done |
| ACK-106 Reading the farmer details | Trust AI farmers in the Farmer Directory; tables in the online database | Done |
| ACK-74 Receiving events | Signed events from Trust AI start calls; FPO events are stored; never twice | Done |
| Extra (no task yet) | Call button with a choice of call; visit and advisory calls in Call Logs | Done |
| ACK-71 WhatsApp | Price comparison; WhatsApp after every call straight through Meta | Code ready, paused until the details are ready |

Also on this branch: ACK-75 (Neha), the 4 standard call results stored with every call.

## Try it yourself
Run `python mock-trust-ai/run_demo.py --dashboard`. Open the mock at http://127.0.0.1:8090 and Agrythm Connect at
http://127.0.0.1:5174 (sign in with the login it prints).
- Demo farmers (Ravi, Shankrappa, Lakshmi): pretend calls with a fixed result. No phone rings.
- A farmer you add with your own number: your phone really rings.

## Waiting for the team
- **Approval to merge** pull request #87 into main (then the online dashboard shows all this).
- **WhatsApp:** the Meta business details, sender number and the 6 templates (steps in "META_WhatsApp_Setup").
- **A Jira task** for the "Extra" work.
- **Daily weather calls:** switch them from the farmer sheet to the farmer tables? (ready, one setting, off).
- **Visit calls at night:** today a visit or advisory call is placed as soon as the event arrives, at any hour. Should
  they wait for the calling window (05:00 to 22:00) like the daily weather calls?
- **Calls 02 to 04** (bill ready, handover): their events are already received and stored.
