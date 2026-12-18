# Mock Trust AI: new design and the Real / Simulated switch

**Sprint 2 · 17 Dec 2026 · Harshith · Status: branch `feat/mock-trust-ai-redesign`, waiting for the user's review**

## What changed
- **New design:** dark header with the role tabs (Admin, Agronomist, FPO), a farmer list with search, and the farmer's
  page with the visit, advisory and calls. Works on a computer, tablet and phone.
- **Less detail:** no demo or real farmer tags, no extra notes. The Calls box is small and opens when clicked, and a
  planned call shows when it will ring.
- A link back to the Agrythm Connect dashboard in the header.
- **Real / Simulated switch** in the header of the local demo. **Simulated** stops only the phone calls; emails and
  WhatsApp still go if they are set up. **Real** makes real calls. The demo always starts in Simulated.
- The visit text shows the real wait before the call (3 minutes in Testing mode).
- Demo farmers are added only once; after a clear they do not come back.

## How to check
Run the local demo and open Mock Trust AI. Switch Real / Simulated in the header.

## For developers
`gate0/frontend/public/mock-trust-ai.html`, `panels.js`, `gate0/backend/trust_ai_demo/server.py`,
`mock-trust-ai/run_demo.py` (`DemoMode`), tests `mock-trust-ai/tests/test_demo_mode.py`.
