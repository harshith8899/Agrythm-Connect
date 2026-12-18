# WhatsApp for every farmer message

**Sprint 2 · 15 Dec 2026 (templates updated 17 to 18 Dec) · Harshith · Status: branch `feat/fpo-t1-t2` and later
branches, not merged; templates submitted to Meta on 18 Dec, waiting for approval**

## What it is
Every message to a farmer goes on WhatsApp, as a short English template approved by Meta.
- **No WhatsApp on that number:** an SMS instead (simulated until an SMS provider is set up).
- **WhatsApp not set up yet:** an email.
- Meta's delivery reports update each message's status.

## The templates (submitted 18 Dec 2026, Utility, English)
| Template | When |
|---|---|
| `agrythm_visit_observations` | After a visit call: the visit and what was seen. Sent only when there are observations |
| `agrythm_visit_summary` | After the one evening call: what was seen and what to do, for every plot, in one message |
| `agrythm_crop_advisory` | After an advisory call: the approved advice |
| `agrythm_products_ready` | After the products-ready call: the bill and pickup or delivery |
| `agrythm_weather_update`, `_missed_call`, `_callback`, `_callback_missed`, `_today` | Weather calls |

## Still open
- Meta's approval of the templates.
- A real sender number: the test number reaches only 5 verified phones.
- SMS needs DLT registration.
- Kannada templates, after a native speaker reads them.

## For developers
`gate0/backend/weathercall/messages.py`, `service.py` (`send_whatsapp_once`), `adapters/meta_whatsapp.py`,
`whatsapp_setup.py`; setup steps in `gate0/docs/META_WHATSAPP_SETUP.md`.
