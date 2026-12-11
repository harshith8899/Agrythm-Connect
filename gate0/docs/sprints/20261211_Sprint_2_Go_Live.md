# Going live: Sprints 1 and 2

**Date:** 11 Dec 2026. **Status:** merged into `main`; Render and Cloudflare publish `main` by themselves once the checks pass.

## What goes live
- All the Sprint 1 and 2 work: the advisory calls, the after-spray check, FPO calls, emails, incoming calls, the new Call Logs.
- A **Mock Trust AI** button in the dashboard's menu. It opens the Mock Trust AI page. You must be signed in to the dashboard.

Not included: Neha's ACK-91 commit (8 Dec, branch `feat/mock-trust-ai`). It changes the same files in other ways and has to be
combined with the newer work first.

## Settings to add on Render (the service, Environment)
| Name | Value | What it does |
|---|---|---|
| `MOCK_TRUST_AI` | `on` | Switches on the Mock Trust AI page |
| `GATE0_VISIT_TEST_PHONE` | your own test phone | All advisory calls ring only this phone. Remove it when you are ready for farmers. |
| `SARVAM_VISIT_APP_ID` | `Agrythm-con-342cced9-b26f` | The advisory agent. Until it is set, advisory calls are only simulated. |
| `SARVAM_VISIT_APP_VERSION` | `26` | The agent's version |
| `SARVAM_VISIT_OBSERVATIONS` | `on` | The agent tells the farmer what was seen on the visit |
| `SARVAM_VISIT_IDENTITY` | `on` | Needed: without it a farmer we call hears the greeting for incoming calls |
| `SARVAM_VISIT_WEATHER_TOOL` | `on` | Weather during an advisory call |
| `GATE0_AGENT_TOOL_TOKEN` | the same secret as in Sarvam | Lets the agent ask for the weather |
| `SARVAM_INBOUND_DEPLOYMENT_ID` | `Agrythm-adv-a4d21518-1feb` | Incoming calls (change the old value) |
| `SARVAM_INBOUND_APP_ID` | `Agrythm-con-342cced9-b26f` | Incoming calls are answered by the advisory agent |
| `SARVAM_INBOUND_ADVISORY` | `on` | Shows those incoming calls in Call Logs |

## Cloudflare
Nothing to change. It only needs its two settings, which it already has (`BACKEND_URL`, `API_TOKEN`).

## Supabase
Run `gate0/supabase/wake_rules.agrythm.sql` once in the SQL Editor. Without it the sleeping server is not woken for planned
advisory calls, so they are late, or a repeat try is missed.
