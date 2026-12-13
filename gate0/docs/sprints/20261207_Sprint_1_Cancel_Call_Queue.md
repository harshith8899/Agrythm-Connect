# Sprint 1: Cancel the call queue

Date: 7 Dec 2026. Branch: `feat/cancel-call-queue` (built on `feat/ack-79`).

## What was asked
An option in Agrythm Connect to cancel calls waiting in the queue: "whichever call in queue should cancel".

## What it does
- **One call.** Open a call that shows *In Queue* or *Retrying*. A yellow box says "Waiting in the queue. Next try: HH:MM" with a **Cancel this call** button. After you confirm, that call will not be placed.
- **Everything waiting.** The **Cancel queue** button in the header cancels every waiting call at once and shows how many were cancelled.

## What counts as waiting
- A weather call retry that has not run yet.
- A farmer not yet called in a send that is running (still *In Queue*).
- A visit acknowledgement or advisory call that is retrying, or held for the calling hours.

## What it does not touch
- A call already on the phone. It finishes as normal.
- Booked callbacks. They keep their own cancel button (Neha's case screen).

## What is saved
- The call is saved as not reached: state *No Answer*, outcome *Unresolved*, with the note "Cancelled by <user>". It shows under *Needs Attention*.
- The planned retry time is cleared, so the call no longer shows as *Retry Scheduled*.
- For a visit or advisory call, Trust AI is told the call was cancelled.

## How it was checked
- 5 new tests in `gate0/backend/tests/test_cancel_queue.py`. The full suites pass: gate0 560 passed (9 skipped), Pilot 184, mock Trust AI 19.
- A live check in the test demo with no Sarvam use (simulated calls, local data). A retrying visit call for a demo farmer was cancelled from the call details, and another from the header button. In both cases the retry was not placed and the mock Trust AI received "cancelled".

## API
- `POST /api/calls/<call id>/cancel` with optional `{"reason": "..."}`. The id is a visit event id or `<farmer id>-<YYYY-MM-DD>` for a weather call.
- `POST /api/queue/cancel-all` returns `{"cancelled": n}`.
