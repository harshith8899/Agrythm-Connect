# Two kinds of advisory: Product and Custom

**Sprint 2 · 14 Dec 2026 · Harshith · Decided in the meeting of 13 Dec · Status: branch `feat/advisory-types`, not merged**

## What it is
| | Product advisory | Custom advisory |
|---|---|---|
| What it holds | Products and doses | Advice only (e.g. "stop watering for two days") |
| FPO | Gets the products ready and sends the bill | Not involved |
| The call | After the FPO, asks if the farmer has the products, then the steps | Called directly, reads the advice |
| After-spray check next morning | Yes | No |

The agronomist chooses Product or Custom in the advisory box. Both can be dictated and polished.

## How to check
Mock Trust AI: write a Custom advisory and approve it. Agrythm Connect calls without waiting for the FPO and the call
reads the advice (agent version 30, call type `custom_advisory`).

## For developers
`gate0/backend/weathercall/call_packet.py`, `visits.py`, `adapters/trust_ai_http.py`,
`gate0/backend/trust_ai_demo/mock_trust_ai.py`, tests `test_custom_advisory.py`.
