# Sprint 1 · Progress so far (Harshith) · 4 Dec 2026

## The big picture
1. **Trust AI** (for now a stand-in we built, "the mock") holds the farmers, their farms, crops, visits and advisories.
2. When an agronomist **finishes a field visit** or **approves an advisory**, Trust AI tells Agrythm Connect.
3. **Agrythm Connect calls the farmer** (the voice agent), and sends the result back to Trust AI.
4. Staff see everything in **Agrythm Connect's dashboard**: the farmers (Farmer Directory) and every call (Call Logs),
   and can also call a farmer by hand.
5. Soon, the farmer also gets the information **in writing on WhatsApp**.

## Tasks
| Task | What it gave us | Status |
|---|---|---|
| ACK-104 Farmer details storage | 6 tables for farmers, farms, crops, inputs, visits, advisories | Done, pushed |
| ACK-105 Test farmers + Add farmer form | 3 demo farmers (pretend calls, 3 different results) and real farmers you add | Done, pushed |
| ACK-106 Reading the farmer details | Trust AI farmers shown in the Farmer Directory; tables in the online database | Done, pushed |
| Extra (no task yet) | Call button with a choice of call; visit and advisory calls in Call Logs | Waiting for approval |
| ACK-71 WhatsApp | Price comparison; WhatsApp after every call through MSG91, switched off until set up | Code ready, waiting for MSG91 |
| ACK-74 Receiving Trust AI events | Trust AI events already start calls; FPO events not yet | Not started as its own task |

## Try it yourself
Run `python mock-trust-ai/run_demo.py --dashboard`. Open the mock at http://127.0.0.1:8090 and Agrythm Connect at
http://127.0.0.1:5174 (sign in with the login it prints).

## Waiting for the team
- MSG91: startup credits, WhatsApp number and the 6 templates (steps in "MSG91_WhatsApp_Setup").
- A Jira task for the "Extra" work.
- Merging this branch, so the online dashboard shows it too.
- Switching the daily weather calls from the sheet to the farmer tables.
