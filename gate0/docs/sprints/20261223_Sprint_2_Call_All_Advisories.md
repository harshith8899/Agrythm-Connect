# Call all advisories, and wake the server

**Sprint 2 · 23 Dec 2026 · Harshith · Status: live since 23 Dec 2026; tested with simulated calls, not yet with a real one**

## Why
The agronomist should not start every call by hand. And when the server slept, the buttons to wake it could not be found.

## What was done
- **Call advisories** (Trust AI page, Admin): reads the sheet, lists every plot, and calls all chosen ones after one confirmation.
- Rows with a missing dose, no phone (real calls) or already sent are left out, with the reason.
- One call per phone number, two at a time. Real calls stay inside the calling hours.
- Farmers can be imported from the live Google Sheet too.
- **Wake the server** and **Open server** now show on the dashboard after the sign-in; the Trust AI page has **Open server**.

## Checked
All automatic tests, except one that needs a library missing on this laptop. In the browser with a made-up workbook: list, confirm,
and the simulated call went out by itself. The sleeping-server message was checked with the test server stopped.

## Still open
- The Google Sheets key on the live server. Until then the workbook is chosen as a file.
- More than two calls at a time: depends on the Sarvam plan and on Vobiz's limit.
- A server plan that does not sleep.
- One real test call.
