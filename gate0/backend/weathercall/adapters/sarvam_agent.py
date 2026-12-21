"""Calls through a Sarvam Voice Agent (Samvaad). The agent speaks our script, so no separate TTS step is needed.

Pair them in .env:  GATE0_VOICE=sarvam_agent  GATE0_TELEPHONY=sarvam_agent
- SarvamAgentVoice does no synthesis; it packs the message and language into the audio reference.
- SarvamAgentTelephony places an instant outbound call in the farmer's language, then polls the Analytics API
  until the attempt has an outcome. The agent opens with its own intro and speaks the weather from variables, which
  only campaign mode (campaign.py) sends; this one-farmer path sends none. Setup of the agent: docs/SARVAM_SETUP.md.

API: POST https://apps.sarvam.ai/api/outbounds/v1/orgs/{org}/workspaces/{ws}/outbounds  (header X-API-Key)
     GET  https://apps.sarvam.ai/api/analytics/v1/{org}/{ws}/{app}/attempts?filter_conditions=[attempt_id]
Analytics responses carry the farmer's full phone number; only the status fields are read and nothing is kept.
"""
from __future__ import annotations

import json
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from ..contracts import AttemptStatus, Language, ProviderCallResult

BASE = "https://apps.sarvam.ai/api"
_LANG_NAMES = {Language.HI: "Hindi", Language.EN: "English", Language.KN: "Kannada", Language.TE: "Telugu"}
_STATUS = {"connected": AttemptStatus.ANSWERED, "no_answer": AttemptStatus.NO_ANSWER,
           "busy": AttemptStatus.BUSY, "failed": AttemptStatus.FAILED}


def is_test_call(item: dict) -> bool:
    """A chat or call test made in the Sarvam console (or by its tools): never a farmer's call."""
    return str(item.get("is_debug_call") or "").strip().lower() in ("1", "true")


def _result_from(item: dict, attempt_id: str):
    """What Sarvam's record of one call says, or None while it does not say yet."""
    status = _STATUS.get(item.get("connectivity_status") or "")
    if status is None:
        return None
    reason = item.get("failure_reason") or ""
    duration = int(item.get("duration_in_seconds") or 0)
    if status is AttemptStatus.ANSWERED and _is_network_drop(item.get("ended_by")):
        return ProviderCallResult(AttemptStatus.FAILED, provider_call_id=attempt_id, duration_s=duration, error="network_drop")
    return ProviderCallResult(status=status, provider_call_id=attempt_id, duration_s=duration,
                              error="" if reason in ("", "NO_FAILURE_REASON") else reason[:80])


# no internet here for a moment (field test, 18 Dec 2026: one farmer's last try was lost to it)
OFFLINE = (urllib.error.URLError, ConnectionError, TimeoutError)
NOT_SENT_WAITS = (5, 15, 30)            # seconds between tries to place a call that never left this computer


def never_sent(exc: Exception) -> bool:
    """The request certainly did not reach Sarvam: the name was not found, or no connection was made. A timeout or a cut
    connection is not certain, so that call is never placed again at once: the farmer could be rung twice."""
    if isinstance(exc, urllib.error.HTTPError) or not isinstance(exc, urllib.error.URLError):
        return False
    why = exc.reason
    return isinstance(why, (socket.gaierror, ConnectionRefusedError)) or (
        isinstance(why, OSError) and getattr(why, "errno", None) in (101, 113, 10051, 10065))      # network, host unreachable


class SarvamAgentVoice:
    def synthesize(self, text: str, language: Language) -> str:
        return json.dumps({"text": text, "language": _LANG_NAMES[language]}, ensure_ascii=False)


def to_e164(phone: str, country_code: str = "91") -> str:
    digits = re.sub(r"\D", "", phone)
    if phone.strip().startswith("+"):
        return "+" + digits
    if len(digits) == 10:
        return f"+{country_code}{digits}"
    if len(digits) == 12 and digits.startswith(country_code):
        return "+" + digits
    raise ValueError("phone number is not a 10-digit Indian mobile or E.164 number")


_NORMAL_ENDS = {"", "AGENT_ENDS", "USER_ENDS", "TIMEOUT", "NO_END_REASON"}


def _is_network_drop(ended_by) -> bool:
    """A connected call that ended for a reason other than the agent, the farmer or the time limit was cut by the
    line (the exact Sarvam value is not documented, so any other end reason counts as a drop)."""
    return str(ended_by or "").upper() not in _NORMAL_ENDS


class SarvamAgentTelephony:
    _NEEDED = ("SARVAM_ORG_ID", "SARVAM_WORKSPACE_ID", "SARVAM_APP_ID", "SARVAM_CONNECTION_ID", "SARVAM_AGENT_PHONE")

    def __init__(self, env: dict | None = None, opener=urllib.request.urlopen, sleep=time.sleep, now=None):
        e = env if env is not None else os.environ
        self._key = e.get("SARVAM_AGENT_API_KEY") or e.get("SARVAM_API_KEY", "")
        missing = [k for k in self._NEEDED if not e.get(k)] + ([] if self._key else ["SARVAM_AGENT_API_KEY"])
        if missing:
            raise ValueError(f"Sarvam agent calling needs {missing} in gate0/.env (see docs/SARVAM_SETUP.md)")
        self.org, self.ws, self.app = e["SARVAM_ORG_ID"], e["SARVAM_WORKSPACE_ID"], e["SARVAM_APP_ID"]
        self.app_version = int(e.get("SARVAM_APP_VERSION", 1))
        self.connection_id, self.agent_phone = e["SARVAM_CONNECTION_ID"], e["SARVAM_AGENT_PHONE"]
        self.poll_seconds = int(e.get("SARVAM_POLL_SECONDS", 5))
        self.timeout_seconds = int(e.get("SARVAM_CALL_TIMEOUT_SECONDS", 300))
        self._open, self._sleep = opener, sleep
        self._live = 0                                   # calls being waited on right now
        self._live_lock = threading.Lock()
        self._now = now or (lambda: datetime.now(timezone.utc))

    def __repr__(self) -> str:
        return f"SarvamAgentTelephony(app={self.app!r})"

    def _request(self, url: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                     method="POST" if body is not None else "GET",
                                     headers={"X-API-Key": self._key, "Content-Type": "application/json"})
        for wait in (*NOT_SENT_WAITS, None) if body is not None else (None,):
            try:
                with self._open(req, timeout=30) as resp:
                    return json.load(resp)
            except urllib.error.URLError as exc:
                if not never_sent(exc):
                    raise
                if wait is None:
                    exc.not_sent = True                  # for the caller: no call went out, this try does not count
                    raise
                self._sleep(wait)

    def place_call(self, phone: str, audio_ref: str) -> ProviderCallResult:
        msg = json.loads(audio_ref)
        started = self._now()
        created = self._request(f"{BASE}/outbounds/v1/orgs/{self.org}/workspaces/{self.ws}/outbounds", {
            "app_config": {
                "app_id": self.app, "app_version": self.app_version,
                "connection_config": {"connection_id": self.connection_id, "agent_phone_number": self.agent_phone},
                # The agent opens with its own intro and gives the weather from per-farmer variables, which this
                # one-farmer path cannot carry yet (the engine hands over only the text). Campaign mode sends them.
                # Sarvam rejects a variable the agent does not declare, so none is sent here.
                "app_overrides": {"initial_language_name": msg["language"]},
            },
            "user_config": {"user_phone_number": to_e164(phone)},
        })
        attempt_id = created["attempt_id"]
        return self._wait_for_outcome(attempt_id, started)

    def poll_every(self, floor: int | None = None) -> int:
        """Seconds between looks at Sarvam for one call. With many calls on the phone at once each one looks less often, so the
        whole group stays at about 5 looks a second however many farmers are being called (at most 30 s between looks)."""
        return min(30, max(floor or self.poll_seconds, -(-self._live // 5)))

    def _wait_for_outcome(self, attempt_id: str, started: datetime) -> ProviderCallResult:
        with self._live_lock:
            self._live += 1
        try:
            return self._wait_for_outcome_inner(attempt_id, started)
        finally:
            with self._live_lock:
                self._live -= 1

    def _wait_for_outcome_inner(self, attempt_id: str, started: datetime) -> ProviderCallResult:
        filters = json.dumps([{"field": "attempt_id", "operator": "equals", "value": attempt_id}])
        waited = 0
        while waited < self.timeout_seconds:
            every = self.poll_every()
            self._sleep(every)
            waited += every
            # end time moves each poll, so the 60 s response cache never hands back a stale page
            q = urllib.parse.urlencode({
                "start_datetime": (started - timedelta(minutes=5)).isoformat(timespec="seconds"),
                "end_datetime": (self._now() + timedelta(minutes=5)).isoformat(timespec="seconds"),
                "filter_conditions": filters, "limit": 5,
            })
            try:
                items = self._request(f"{BASE}/analytics/v1/{self.org}/{self.ws}/{self.app}/attempts?{q}").get("items", [])
            except urllib.error.HTTPError:
                raise
            except OFFLINE:
                continue                                 # the call goes on at Sarvam: look again, never give it up
            item = next((i for i in items if i.get("attempt_id") == attempt_id), None)
            result = _result_from(item or {}, attempt_id)
            if result is None:
                continue
            return result
        return ProviderCallResult(AttemptStatus.FAILED, provider_call_id=attempt_id, error="outcome_not_reported_in_time")

    def find_call(self, phone: str, start: datetime, end: datetime):
        """A call that was placed but whose result the backend never saved (the process stopped mid-call): look it up at
        Sarvam by the last 4 digits of the number and the time window. Returns (result, when it ended in UTC) or None."""
        last4 = re.sub(r"\D", "", phone or "")[-4:]
        q = urllib.parse.urlencode({
            "start_datetime": start.astimezone(timezone.utc).isoformat(timespec="seconds"),
            "end_datetime": end.astimezone(timezone.utc).isoformat(timespec="seconds"), "limit": 50})
        items = self._request(f"{BASE}/analytics/v1/{self.org}/{self.ws}/{self.app}/attempts?{q}").get("items", [])
        # only a call we placed: the farmer ringing the line minutes before is not the result of our call, nor is a chat test
        mine = sorted((i for i in items if str(i.get("channel_direction") or "").strip().lower() != "inbound"
                       and not is_test_call(i) and last4 and str(i.get("user_contact_masked") or "")[-4:] == last4),
                      key=lambda i: i.get("attempted_at") or "")
        for item in mine:
            result = _result_from(item, item.get("attempt_id") or "")
            if result is not None:
                began = datetime.fromisoformat(str(item["attempted_at"]).replace("Z", "")).replace(tzinfo=timezone.utc)
                return result, began + timedelta(seconds=result.duration_s or 0)
        return None
