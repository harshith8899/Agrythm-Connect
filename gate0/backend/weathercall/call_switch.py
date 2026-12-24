"""The Real / Simulated switch on the live server (user, 18 Dec 2026), shown at the top of Mock Trust AI.

Simulated: no phone rings for any call Agrythm Connect makes (weather, observation, advisory, products ready); the results
are made up. Emails and WhatsApp still go out, as on the laptop demo. Farmers can still ring us: the incoming line keeps
knowing them, and their calls are read as usual.

Each side starts clean (user, 20 Dec 2026): what was told in a simulated call was never told to the farmer, so after
switching back to Real the same visit or advisory rings him, today's weather too, and no simulated call still waiting
ever rings. Real calls that were waiting stay waiting while calls are simulated, and go out once it is Real again.

The choice is saved, so a restart or the server waking up keeps it. It starts as Real: what the server is set up for."""
from __future__ import annotations

import threading
from datetime import datetime, timedelta

from .adapters.dialers import MockDialler, MockVisitDialler

KEY = "calls_simulated"
SIMULATED_IDS = ("mock-", "SIM-")


class SwitchedDialler:
    """Places calls for real or simulated. Everything else (the incoming line, recordings, a call already on the phone)
    always goes to the real one, so switching in the middle of a call loses nothing."""
    def __init__(self, real, simulated):
        self.real, self.simulated, self.simulate = real, simulated, False

    def _of(self, attempt_id):
        return self.simulated if str(attempt_id or "").startswith(SIMULATED_IDS) else self.real

    @property
    def live(self) -> bool:
        return bool(getattr(self.real, "live", False)) and not self.simulate

    @property
    def mode(self) -> str:
        return self.simulated.mode if self.simulate else self.real.mode

    def place(self, phone, language_name, variables):
        return (self.simulated if self.simulate else self.real).place(phone, language_name, variables)

    def outputs(self, attempt_id):
        return self._of(attempt_id).outputs(attempt_id)

    def recording(self, attempt_id):
        return self._of(attempt_id).recording(attempt_id)

    def __getattr__(self, name):                             # inbound_ready, find_inbound_calls, app_version, ...
        if name in ("real", "simulated"):
            raise AttributeError(name)
        return getattr(self.real, name)


class CallSwitch:
    def __init__(self, service, visits):
        self.service, self.visits = service, visits
        self._lock = threading.Lock()
        self._weather = service.dialler = SwitchedDialler(service.dialler, MockDialler())
        self._visits = visits.dialler = SwitchedDialler(visits.dialler, MockVisitDialler())
        self.test_phone = ("******" + visits.test_phone[-4:]) if getattr(visits, "test_phone", "") else ""
        self._apply(service._get_setting(KEY) != "1")

    def _apply(self, real: bool) -> None:
        self._weather.simulate = self._visits.simulate = not real

    def set(self, real: bool, by: str = "") -> dict:
        with self._lock:
            was = not self._weather.simulate
            self.service._set_setting(KEY, "0" if real else "1")       # saved first: a restart must never undo it
            self._apply(bool(real))
            if real and not was:
                for clean in (lambda: self.visits.drop_simulated(by), self.service.forget_simulated_today):
                    try:
                        clean()
                    except Exception as exc:                        # the switch itself always works; a simulated call still
                        print(f"call switch: {type(exc).__name__} while clearing simulated calls")    # waiting is stopped when due
            if was != bool(real):
                self.service.app_settings.log("calls_real", "Real" if was else "Simulated", "Real" if real else "Simulated", by)
        return self.status()

    def rings_at(self, at: datetime) -> datetime:
        """When a visit or advisory call planned for this time really goes: outside the calling hours, at their next start."""
        return at if self._visits.simulate else self.visits._window_fit(at)

    def _waits_until(self) -> str:
        """For Trigger's question (user, 24 Dec 2026: one sent at 21:11 was expected at once): when calls sent now ring, if not now."""
        if not hasattr(self.visits, "_window_fit"):
            return ""
        soon = self.visits._now() + timedelta(seconds=35)    # a triggered call goes about half a minute after the yes
        at = self.rings_at(soon)
        return at.isoformat(timespec="minutes") if at != soon else ""

    def status(self) -> dict:
        ok = {"calls": bool(getattr(self._visits.real, "live", False)) and bool(getattr(self._weather.real, "live", False)),
              "email": bool(getattr(self.service.mailer, "live", False)),
              "whatsapp": bool(getattr(self.service.whatsapp, "live", False))}
        real = not self._weather.simulate
        return {"real": real, "live_server": True, "test_phone": self.test_phone, "ready": ok, "waits_until": self._waits_until(),
                "parts": {k: "simulated" if k == "calls" and not real else "real" if v else "not set up" for k, v in ok.items()}}
