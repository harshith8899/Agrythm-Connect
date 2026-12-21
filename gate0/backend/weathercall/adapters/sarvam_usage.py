"""Read-only look at Sarvam's call records: what was dialled, how long each call lasted, why a call failed.

Sarvam documents no endpoint for the credit balance, so the dashboard shows only what these records give (calls,
billed minutes and an estimated amount); the balance is on Sarvam's Settings -> Billing page. Phone numbers in the failure text are masked
and the full number Sarvam returns in each record (`user_contact`) is never read.
"""
from __future__ import annotations

import os
import urllib.parse
from datetime import datetime

from .sarvam_agent import BASE
from .sarvam_campaign import SarvamCampaigns, scrub

_FIELDS = ("attempted_at", "connectivity_status", "duration_in_seconds", "app_version")


class SarvamUsage(SarvamCampaigns):
    def __init__(self, env: dict | None = None, **kw):
        super().__init__(env=env, **kw)
        e = env if env is not None else os.environ
        # every Agrythm agent costs credits: the weather agent, the visit/advisory agent and the call-back line's agent
        # (13 Dec 2026: the advisory calls were not counted, so the credits never went down)
        extra = (e.get("SARVAM_VISIT_APP_ID"), e.get("SARVAM_INBOUND_APP_ID"), e.get("SARVAM_ONE_WAY_APP_ID"))
        self.apps = tuple(dict.fromkeys(a.strip() for a in (self.app, *extra) if a and a.strip()))

    def __repr__(self) -> str:
        return f"SarvamUsage(apps={self.apps!r})"

    def attempts_between(self, start: datetime, end: datetime) -> list[dict]:
        """Every attempt in the window (timezone-aware datetimes) of every Agrythm agent, with only the fields we use."""
        out: list[dict] = []
        for app in getattr(self, "apps", None) or (self.app,):
            out.extend(self._app_attempts(app, start, end))
        return out

    def _app_attempts(self, app: str, start: datetime, end: datetime) -> list[dict]:
        out, offset = [], 0
        while True:
            q = urllib.parse.urlencode({"start_datetime": start.isoformat(timespec="seconds"),
                                        "end_datetime": end.isoformat(timespec="seconds"),
                                        "limit": 1000, "offset": offset, "sort_by": "attempted_at"})
            page = self._request(f"{BASE}/analytics/v1/{self.org}/{self.ws}/{app}/attempts?{q}")
            for i in page.get("items", []):
                slim = {k: i.get(k) for k in _FIELDS}
                reason = i.get("failure_reason")
                slim["failure_reason"] = None if reason in (None, "", "NO_FAILURE_REASON") else scrub(str(reason))
                out.append(slim)
            if not page.get("next_page_uri"):
                return out
            offset += 1000


def make_usage(env: dict | None = None) -> SarvamUsage | None:
    """The reader when the Sarvam settings in .env are complete, else None (simulated mode)."""
    e = env if env is not None else os.environ
    if e.get("GATE0_TELEPHONY") != "sarvam_agent":
        return None
    try:
        return SarvamUsage(env=e)
    except ValueError:
        return None
