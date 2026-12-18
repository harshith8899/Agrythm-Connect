# Call timing modes: Testing, Immediate, Production

**Sprint 2 · 13 Dec 2026 · Neha (with Harshith) · Status: merged into `main`**

## What it is
A choice in Settings that sets every wait at once, so a demo does not have to wait hours.

| Mode | What happens | Where |
|---|---|---|
| **Testing** | Every wait is 3 minutes (visit call, FPO wait, after-spray check, retries) and the call hours are ignored | Local demo only |
| **Immediate** | No waits at all | Local demo only |
| **Production** | The real rules: visit call 4 hours after the visit, FPO wait by the T+1 rule, after-spray check next morning, calls 08:00 to 20:00, 3 tries | Always on the live server |

The live server refuses Testing and Immediate, because it calls real farmers.

## How to check
In the local demo, Settings, Call timing mode: choose Testing, mark a visit done in Mock Trust AI, and the call comes
about 3 minutes later.

## For developers
`gate0/backend/weathercall/app_settings.py` (`MODE_PRESETS`), `SettingsView.jsx`, `mock-trust-ai/run_demo.py`.
