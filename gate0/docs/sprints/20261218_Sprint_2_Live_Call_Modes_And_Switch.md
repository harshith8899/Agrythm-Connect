# Call modes and the Real / Simulated switch on the live site

**Sprint 2 · 18 Dec 2026 · Harshith · Status: built and tested on the branch `feat/live-modes-and-switch`, not merged yet**

## Call modes (Settings, Calls)
- **Testing:** every wait is 3 minutes, and retries too. **Immediate:** no wait. **Production:** the normal waits.
- The live site now shows all three, and the switch for 3-minute retries. Before, only the laptop demo had them.
- On the live site, calls go only inside the calling hours, in every mode. Only the laptop demo also rings at night.
- Only an administrator can change them.

## Real / Simulated switch (top of Mock Trust AI)
- **Real:** farmers get phone calls. **Simulated:** no phone rings for any call we make, and the results are made up.
- Emails and WhatsApp still go out in Simulated, to the farmer too when they are set up.
- A call due while it is Simulated counts as made. It does not ring later.
- Farmers can still ring us, and the incoming line still knows them.
- The choice is kept after a restart. It starts as Real.
- Only an administrator can switch. Settings shows who switched and when.

## Before real farmers are called
Check that the switch says **Real** and the mode is **Production**.

## For developers
`weathercall/call_switch.py`, `app_settings.py` (`modes_skip_hours`), tests `test_call_switch.py`, `test_app_settings.py`.
