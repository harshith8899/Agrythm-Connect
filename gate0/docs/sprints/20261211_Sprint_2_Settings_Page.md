# Settings page in the Agrythm Connect dashboard

**Sprint 2 · 11 Dec 2026 (updated 13 Dec) · Harshith · Status: merged into `main`, live**

## What it is
A Settings page in the dashboard menu, so the team can change how calls and messages work without changing code.

## What you can set
- **Call hours:** visit and advisory calls (default 08:00 to 20:00), weather calls, soil test messages.
- **Daily weather call time**, **tries per call** (1 to 3) and the **wait between tries**.
- **Calls and messages switched on or off separately** for weather, visits and advisories. If a call is off but its
  message is on, the farmer gets the message instead of the call.
- **Pause calls:** calls that come due wait until calls are switched back on.
- **Messages to farmers:** WhatsApp and email, WhatsApp only, or email only.
- **Escalation emails:** on or off, which escalations, and which people are told.
- **History:** every change is listed with who changed it and when.

## How to check
Open the dashboard, then Settings. Change a value, Save, and see it in the history at the bottom.

## Still open
Nothing.

## For developers
`gate0/backend/weathercall/app_settings.py`, `gate0/frontend/src/components/SettingsView.jsx`, tests in
`gate0/backend/tests/test_app_settings.py`.
