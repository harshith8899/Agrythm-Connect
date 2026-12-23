# Product advisory form

**Sprint 2 · 23 Dec 2026 · Team meeting of 21 Dec · Status: built and tested with simulated calls**

## Why
On the product call of 21 Dec the farmer heard a dose that was not filled in, "sticker" was taken for another product, and he was asked
five times whether it was clear.

## What it does
- **One table for each product:** technical name, brand, dose, dose for a 15-litre tank, how to use it, when, quantity to buy.
- **15-litre tank:** worked out from the dose, for example 500 g per 200 litre barrel is 37.5 g. When the dose does not say for how
  much water, the agronomist types it. It is never guessed.
- **Mixing order:** products are read from top to bottom. A tick says that a product goes in the same tank as the one above.
- **No dose, no approval:** a step without a dose, such as "Remove affected clumps", gets a "-".
- **Not bought yet:** the farmer hears the doses anyway, in the same call.
- **After the call:** the agronomist's own words ("spray thoroughly on foliage") no longer raise a false follow-up.

## How to check
On Simulated: write two products, leave one dose empty and press Approve. It is refused. Fill it in and approve.

## For developers
`weathercall/products.py`, `trust_ai_http.prescription_text`, `mock_trust_ai.save_advisory` and `approve_advisory`,
`visits._plan_spray_check`, `mock-trust-ai.html` (`stepRow`, `tankDose`). Agent text: `docs/SARVAM_VISIT_AGENT.md`.
