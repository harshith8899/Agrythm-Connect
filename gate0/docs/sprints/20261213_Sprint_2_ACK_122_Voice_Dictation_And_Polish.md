# ACK-122: Voice dictation and polish in Mock Trust AI

**Sprint 2 · 13 to 14 Dec 2026 · Neha (dictation), Harshith (one box, polish) · Status: Neha's part merged into `main`;
the one-box changes are on branch `feat/advisory-types` and later branches, not merged**

## What it is
The agronomist can speak instead of typing, in the visit observation and in the advisory.
- Press the mic in the box and speak in English. It keeps listening through pauses and adds to what was said.
- The text is **polished** at once into clean sentences (custom advice is written as an instruction to the farmer).
  **Undo polish** brings back the words as spoken.
- One advisory box with the mic inside. No Diagnosis box. Unsaved text is kept per farmer until Save, Approve or Visit done.
- Polish also works from the Admin Panel.

## How to check
Mock Trust AI, a farmer, Agronomist Panel: press the mic, speak an observation, stop, and see the polished text.

## Still open
Kannada dictation.

## For developers
`gate0/frontend/public/field_notes.js`, `gate0/backend/trust_ai_demo/field_notes_ai.py`,
`mock-trust-ai/tests/test_field_notes_ai.py`.
