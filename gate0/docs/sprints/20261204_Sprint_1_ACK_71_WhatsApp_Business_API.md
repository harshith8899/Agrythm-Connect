# ACK-71 · WhatsApp messages after calls (Meta WhatsApp Cloud API)

**Sprint 1 · 4 Dec 2026 · Harshith · Status: code ready, pushed to the branch (PR #87); paused until the details are ready**

## In one line
After a call, the farmer can get the same information **in writing on WhatsApp**, sent straight through Meta. Ready to
switch on once the Meta account, number and templates are set up.

## What the farmer will get
| After | WhatsApp message |
|---|---|
| Weather call | today's weather for their village |
| Visit acknowledgement call | "the agronomist visited your field on (date); your advisory is coming" |
| Advisory call | the approved advisory steps in writing (product, dose, how, when) |

- **Demo (test) farmers never get a message.** Only real farmers who agreed to be contacted.
- If WhatsApp fails for a weather message, the email is sent instead (as today).
- While testing, every message can go to **one team phone only**. While visit calls are in test mode, their
  WhatsApp also goes to the test phone, never to the farmer.
- After a visit or advisory call: sent whether the farmer answered or not, but **not when the call failed on our side**.
  The visit message gives the **day of the visit**.

## Why Meta directly (decided 4 Dec 2026)
Same price per message as MSG91 (₹0.115 plus GST) but **no ₹500 monthly fee** and no company in between. For 1,000
farmers with 8 messages a month: about ₹1,086 a month with Meta, ₹1,676 with MSG91. What we give up: MSG91's startup
credits and its support team. MSG91 still works as a second option (one setting).

## What the team needs to do
Follow "META_WhatsApp_Setup": Meta Business account and verification, the app, the sender number, payment card, the 6
templates, and a permanent token. Then give the developer the token and the Phone number ID.

## What is left
- Hindi, Kannada and Telugu templates; read receipts (webhook); SMS for farmers without WhatsApp (ACK-72).

For developers: `adapters/meta_whatsapp.py` (Meta), `adapters/msg91_whatsapp.py` (MSG91 and the chooser
`make_whatsapp`), `messages.py`, `service.py`, `visits.py`, `gate0/.env.example`, `tests/test_meta_whatsapp.py`,
`tests/test_whatsapp.py`.
