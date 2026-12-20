"""What the team may change on the dashboard's Settings page, without a new release.

Saved in dash_settings (key "cfg:<name>") and put to work at once: the running services are given the new value, and get it
again after a restart. A setting nobody has changed keeps the value from the environment (.env, Render) or the code.

Never here: consent, STOP, one call per farmer a day, passwords and keys.

Escalations: when a call needs a person, the people on the list get an email (once per escalation, tried 3 times). It says
which farmer and why, never a phone number. While GATE0_MAIL_TEST_TO is set, every one goes to that address instead.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import uuid
from dataclasses import replace
from datetime import time as dtime, timedelta

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings_log(id TEXT PRIMARY KEY, at TEXT, who TEXT, name TEXT, old TEXT, new TEXT);
CREATE TABLE IF NOT EXISTS escalation_notices(
  notice_id TEXT PRIMARY KEY, farmer_id TEXT, owner TEXT, reason TEXT, name TEXT, email TEXT,
  status TEXT, tries INT, note TEXT, at TEXT);
"""
# name -> (what the history calls it, earliest, latest) for the hours
HOURS = {"visit_hours": ("Visit and advisory call hours", "06:00", "21:00"),
         "weather_hours": ("Weather call hours", "05:00", "22:00"),
         "soil_hours": ("Soil test message hours", "06:00", "22:00")}
LABELS = {**{k: v[0] for k, v in HOURS.items()}, "weather_time": "Daily weather call time", "attempts": "Tries per call",
          "retry_gaps": "Wait between tries", "call_mode": "Call timing mode",
          "visit_delay_min": "Observation call delay", "advisory_delay_min": "Advisory FPO wait",
          "spray_delay_min": "After-spray check delay", "fpo_followup_min": "FPO delivery follow-up delay",
          "fpo_retry_min": "FPO delivery retry delay", "fast_retries_3m": "3-minute retry gaps (testing)",
          "weather_calls": "Weather calls", "weather_messages": "Weather messages",
          "visit_calls": "Observation calls", "visit_messages": "Visit messages", "advisory_calls": "Advisory calls",
          "advisory_messages": "Advisory messages",
          "message_channel": "Messages to farmers", "notify_on": "Escalation emails", "notify_level": "Escalations to email",
          "contacts": "People told about escalations", "evening_call": "All the day's calls at one time",
          "conversation": "Conversation on calls",
          "calls_real": "Calls (Real or Simulated, in Mock Trust AI)"}
CONVERSATIONS = ("two_way", "one_way")       # one_way.py: the message only, the farmer is not asked anything
CHANNELS = ("whatsapp_email", "whatsapp", "email")
CALL_MODES = ("testing", "immediate", "production")
MODE_PRESETS = {
    "testing": {
        "visit_delay_min": 3, "advisory_delay_min": 3, "spray_delay_min": 3,
        "fpo_followup_min": 3, "fpo_retry_min": 3, "fast_retries_3m": True,
    },
    "immediate": {
        "visit_delay_min": 0, "advisory_delay_min": 0, "spray_delay_min": 0,
        "fpo_followup_min": 0, "fpo_retry_min": 0, "fast_retries_3m": False,
    },
    "production": {
        "visit_hours": ["08:00", "20:00"], "visit_delay_min": 240, "advisory_delay_min": -1,
        "spray_delay_min": -1, "fpo_followup_min": 720, "fpo_retry_min": 360,
        "attempts": 3, "retry_gaps": [30, 60], "fast_retries_3m": False,
    },
}
SWITCHES = ("weather_calls", "weather_messages", "visit_calls", "visit_messages", "advisory_calls", "advisory_messages")
DELAYS = ("visit_delay_min", "advisory_delay_min", "spray_delay_min")
BILL_DELAYS = ("fpo_followup_min", "fpo_retry_min")
TRUST_AI = ("visits", "advisory")
LEVELS = ("farmer", "all")                  # farmer: the farmer needs a person; all: also calls that failed technically
GETS = ("own", "all", "backup")             # own: their own farmers; backup: only when nobody else is told
MAX_CONTACTS, MAX_TRIES = 20, 3
MIN_GAP, MAX_GAP = 10, 240                  # minutes between two tries
MIN_DELAY_MIN, MAX_DELAY_MIN = 0, 1440      # 0 (immediate) to 24 hours, for visit ack / advisory FPO wait
MIN_SPRAY_MIN = -1                          # -1 = next morning at visit_hours start (production GR-11)
ALERTS = ("advisory_not_understood", "incoming_escalation", "visit_farmer_issue")   # escalations that are only an alert
_EMAIL = re.compile(r"[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[A-Za-z]{2,}")
_TECHNICAL = re.compile(r"fail|error|interrupted|dropped|unavailable|uncallable|missing|not found|fallback", re.I)


def _clock(text) -> dtime:
    return dtime.fromisoformat(str(text).strip())


def _hours(a: dtime, b: dtime) -> list[str]:
    return [a.strftime("%H:%M"), b.strftime("%H:%M")]


def _who(name: str) -> str:
    return " ".join(str(name or "").casefold().replace(".", " ").split())


class AppSettings:
    # Testing and Immediate (short waits) can be chosen everywhere (user, 18 Dec 2026). Only the local demo also skips the
    # calling hours (run_demo.py sets this): the live server rings real farmers, never outside the hours saved here.
    modes_skip_hours = False

    def __init__(self, service, background: bool = True):
        self.service, self.background = service, background
        self.visits = self.pre = self.bills = None
        self._saving, self._sending = threading.Lock(), threading.Lock()
        self.defaults = {
            "weather_hours": _hours(service.call_from, service.call_to), "weather_time": service.daily_time.strftime("%H:%M"),
            "attempts": min(3, max(1, service.settings.max_attempts)), "retry_gaps": list(service.retry_gaps),
            "call_mode": "production", "fpo_followup_min": 720, "fpo_retry_min": 360,
            "evening_call": "",           # "" off, or "19:00": one call per farmer then, with every plot (17 Dec 2026)
            "message_channel": "whatsapp_email", "weather_calls": True, "weather_messages": True, "notify_on": False, "notify_level": "farmer", "contacts": []}
        with service.lock:
            service.db.executescript(SCHEMA)
            service.db.commit()
        service.state_store.on_escalation = self.escalated
        service.tick_jobs.append(self.deliver)
        self._apply()

    # -- the services the settings work on -----------------------------------------------------------------------------
    def bind_visits(self, visits) -> None:
        self.visits = visits
        visit_delay = max(MIN_DELAY_MIN, min(MAX_DELAY_MIN, round(visits.call_delay.total_seconds() / 60)))
        fw = str(getattr(visits, "fpo_wait", "t+1") or "").strip().lower()
        if fw in ("t+1", "t1"):
            adv_delay = -1                          # the T+1 rule (MoM 13 Dec 2026)
        elif fw in ("0", "off", "no", ""):
            adv_delay = 0
        elif fw == "morning":
            adv_delay = 720
        else:
            try:
                adv_delay = max(MIN_DELAY_MIN, min(MAX_DELAY_MIN, round(float(fw) * 60)))
            except ValueError:
                adv_delay = 720
        sd = getattr(visits, "spray_delay", None)
        spray_min = -1 if sd is None else max(0, min(MAX_DELAY_MIN, round(sd.total_seconds() / 60)))
        fast_3m = getattr(visits, "env_retry_gaps", None) == (3, 3)
        if visit_delay == 3 and adv_delay == 3 and spray_min == 3:
            mode = "testing"
        elif visit_delay == 0 and adv_delay == 0 and spray_min == 0:
            mode = "immediate"
        else:
            mode = "production"
        if not self.modes_skip_hours:                        # the live server starts in Production until a person chooses
            mode, fast_3m = "production", False
        self.defaults.update(
            call_mode=mode,
            visit_hours=_hours(visits.plan_from, visits.plan_to),
            visit_delay_min=visit_delay,
            advisory_delay_min=adv_delay,
            spray_delay_min=spray_min,
            fast_retries_3m=fast_3m,
            conversation="two_way",
            evening_call=visits.evening_at.strftime("%H:%M") if getattr(visits, "evening_at", None) else "",
            **{f"{k}_{x}": True for k in ("visit", "advisory") for x in ("calls", "messages")},
        )
        self._apply()

    def bind_pre(self, pre) -> None:
        self.pre = pre
        self.defaults["soil_hours"] = _hours(pre.open, pre.close)
        self._apply()

    def bind_bills(self, bills) -> None:
        self.bills = bills
        self.defaults["fpo_followup_min"] = max(MIN_DELAY_MIN, min(MAX_DELAY_MIN, int(getattr(bills, "followup_delay_min", 720))))
        self.defaults["fpo_retry_min"] = max(MIN_DELAY_MIN, min(MAX_DELAY_MIN, int(getattr(bills, "followup_retry_min", 360))))
        self._apply()

    # -- reading and saving --------------------------------------------------------------------------------------------
    def values(self) -> dict:
        with self.service.lock:
            rows = self.service.db.execute("SELECT key, value FROM dash_settings WHERE key LIKE 'cfg:%'").fetchall()
        out = dict(self.defaults)
        for key, value in rows:
            try:
                if key[4:] in out:
                    out[key[4:]] = self._clean(key[4:], json.loads(value))
            except (ValueError, TypeError, KeyError):
                pass                                        # a value this version does not understand: the default
        return out

    def _clean(self, name: str, v):
        """The value as it is kept, or ValueError with a text for the person."""
        label = LABELS.get(name, name)
        if name in HOURS:
            _, lo, hi = HOURS[name]
            try:
                a, b = (_clock(x) for x in v)
            except (ValueError, TypeError):
                raise ValueError(f"{label}: give a start and an end time") from None
            if a < _clock(lo) or b > _clock(hi):
                raise ValueError(f"{label}: between {lo} and {hi} only")
            if (b.hour * 60 + b.minute) - (a.hour * 60 + a.minute) < 60:
                raise ValueError(f"{label}: the end must be at least an hour after the start")
            return _hours(a, b)
        if name == "evening_call":                  # "" off, or the time every visit and advisory call is placed
            if v in ("", None):
                return ""
            try:
                t = _clock(v)
            except (ValueError, TypeError):
                raise ValueError(f"{label}: give a time, or leave it empty for off") from None
            if not _clock("06:00") <= t <= _clock("21:00"):
                raise ValueError(f"{label}: between 06:00 and 21:00 only")
            return t.strftime("%H:%M")
        if name == "weather_time":
            try:
                return _clock(v).strftime("%H:%M")
            except ValueError:
                raise ValueError(f"{label}: give a time") from None
        if name == "attempts":
            if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 3:
                raise ValueError(f"{label}: 1, 2 or 3")
            return v
        if name == "retry_gaps":
            if not isinstance(v, list) or len(v) != 2 or any(
                    isinstance(x, bool) or not isinstance(x, int) or not MIN_GAP <= x <= MAX_GAP for x in v):
                raise ValueError(f"{label}: from {MIN_GAP} to {MAX_GAP} minutes")
            return v
        if name == "spray_delay_min":
            if isinstance(v, bool) or not isinstance(v, int) or not MIN_SPRAY_MIN <= v <= MAX_DELAY_MIN:
                raise ValueError(f"{label}: -1 (next morning) or {MIN_DELAY_MIN} to {MAX_DELAY_MIN} minutes")
            return v
        if name == "advisory_delay_min":            # -1: the T+1 rule (bill by 21:00 next day, check call 08:00 after)
            if isinstance(v, bool) or not isinstance(v, int) or not -1 <= v <= MAX_DELAY_MIN:
                raise ValueError(f"{label}: -1 (T+1 rule) or {MIN_DELAY_MIN} to {MAX_DELAY_MIN} minutes")
            return v
        if name in ("visit_delay_min", "advisory_delay_min", *BILL_DELAYS):
            if isinstance(v, bool) or not isinstance(v, int) or not MIN_DELAY_MIN <= v <= MAX_DELAY_MIN:
                raise ValueError(f"{label}: from {MIN_DELAY_MIN} to {MAX_DELAY_MIN} minutes")
            return v
        if name in (*SWITCHES, "notify_on", "fast_retries_3m"):
            if not isinstance(v, bool):
                raise ValueError(f"{label}: on or off")
            return v
        if name == "call_mode":
            if v not in CALL_MODES:
                raise ValueError(f"{label}: choose testing, immediate, or production")
            return v
        if name == "conversation":
            if v not in CONVERSATIONS:
                raise ValueError(f"{label}: choose two-way or one-way")
            return v
        if name in ("message_channel", "notify_level"):
            if v not in (CHANNELS if name == "message_channel" else LEVELS):
                raise ValueError(f"{label}: not one of the choices")
            return v
        if name == "contacts":
            if not isinstance(v, list) or len(v) > MAX_CONTACTS:
                raise ValueError(f"{label}: at most {MAX_CONTACTS}")
            out, seen = [], set()
            for c in v:
                c = c if isinstance(c, dict) else {}
                person, email = str(c.get("name") or "").strip()[:80], str(c.get("email") or "").strip()[:120].lower()
                if not person:
                    raise ValueError("Every person on the list needs a name")
                if not _EMAIL.fullmatch(email):
                    raise ValueError(f"{person}: the email address is not right")
                if email in seen:
                    raise ValueError(f"{person}: this email address is on the list twice")
                if c.get("gets") not in GETS:
                    raise ValueError(f"{person}: choose which escalations to send")
                seen.add(email)
                out.append({"name": person, "email": email, "gets": c["gets"]})
            return out
        raise ValueError("unknown setting")

    def save(self, changes: dict, by: str = "") -> dict:
        """All of the changes, or none."""
        if not isinstance(changes, dict) or not changes:
            raise ValueError("nothing to save")
        with self._saving:
            old = self.values()
            if any(name not in old for name in changes):
                raise ValueError("unknown setting")
            expanded = dict(changes)
            if "call_mode" in expanded:
                cm = self._clean("call_mode", expanded["call_mode"])
                for k, pv in MODE_PRESETS[cm].items():
                    if k in old and k not in expanded:
                        expanded[k] = list(pv) if isinstance(pv, list) else pv
            clean = {name: self._clean(name, v) for name, v in expanded.items()}
            new = {**old, **clean}
            if not _clock(new["weather_hours"][0]) <= _clock(new["weather_time"]) <= _clock(new["weather_hours"][1]):
                raise ValueError("The daily weather call time must be inside the weather call hours")
            if new["notify_on"] and not new["contacts"]:
                raise ValueError("Add at least one person before switching escalation emails on")
            if clean.get("conversation") == "one_way" and not self.visits.one_way_ready:
                raise ValueError("One-way calls are not set up on this server yet (SARVAM_ONE_WAY_APP_VERSION)")
            changed = [n for n in clean if clean[n] != old[n]]
            if "weather_time" in changed:
                self._skip_today(old["weather_time"], new["weather_time"])
            now = self._stamp()
            with self.service.lock:
                for n in changed:
                    self.service.db.execute("INSERT OR REPLACE INTO dash_settings VALUES(?,?)", ("cfg:" + n, json.dumps(new[n])))
                    a, b = (self._shown(n, x) for x in (old[n], new[n]))
                    self.service.db.execute("INSERT INTO settings_log(id, at, who, name, old, new) VALUES(?,?,?,?,?,?)",
                                            (f"{now}-{uuid.uuid4().hex[:8]}", now, by[:80], n, a, b))
                self.service.db.commit()
            self._apply()
            self._after(changed, new)
            return new

    def log(self, name: str, old: str, new: str, by: str = "") -> None:
        """A change made outside this page that belongs in its history (the Real / Simulated switch)."""
        now = self._stamp()
        with self.service.lock:
            self.service.db.execute("INSERT INTO settings_log(id, at, who, name, old, new) VALUES(?,?,?,?,?,?)",
                                    (f"{now}-{uuid.uuid4().hex[:8]}", now, by[:80], name, old, new))
            self.service.db.commit()

    def _stamp(self) -> str:
        return self.service._now().isoformat(timespec="seconds")

    @staticmethod
    def _shown(name: str, v) -> str:
        """For the history. Never an email address."""
        if name == "contacts":
            return ", ".join(c["name"] for c in v) or "nobody"
        if name in HOURS:
            return " to ".join(v)
        if name == "retry_gaps":
            return f"{v[0]} then {v[1]} minutes"
        if name == "spray_delay_min":
            return "next morning" if v < 0 else ("immediate (0 min)" if v == 0 else f"{v} min")
        if name == "advisory_delay_min" and v < 0:
            return "T+1 (bill by 9 PM next day, check call 8 AM the day after)"
        if name in ("visit_delay_min", "advisory_delay_min", *BILL_DELAYS):
            return "immediate (0 min)" if v == 0 else f"{v} min"
        if name == "evening_call":
            return v or "off"
        if name == "call_mode":
            return {"testing": "Testing (3 min flow)", "immediate": "Immediate flow", "production": "Production (original flow)"}.get(v, str(v))
        if isinstance(v, bool):
            return "on" if v else "off"
        return {"two_way": "Two-way", "one_way": "One-way", "whatsapp_email": "WhatsApp, then email", "whatsapp": "WhatsApp only", "email": "Email only",
                "farmer": "Farmer needs help", "all": "Also technical problems"}.get(v, str(v))

    def history(self, limit: int = 20) -> list[dict]:
        with self.service.lock:
            rows = self.service.db.execute("SELECT at, who, name, old, new FROM settings_log ORDER BY at DESC, id DESC LIMIT ?",
                                           (limit,)).fetchall()
        return [{"at": a, "who": w, "what": LABELS.get(n, n), "old": o, "new": v} for a, w, n, o, v in rows]

    # -- putting them to work ------------------------------------------------------------------------------------------
    def _apply(self) -> None:
        v, s = self.values(), self.service
        s.call_from, s.call_to = (_clock(x) for x in v["weather_hours"])
        s.daily_time = _clock(v["weather_time"])
        if s._get_setting("cfg:attempts"):                  # else whatever GATE0_MAX_ATTEMPTS says
            s.settings = replace(s.settings, max_attempts=v["attempts"])
        fast = bool(v.get("fast_retries_3m"))
        s.retry_gaps = (3, 3) if fast else tuple(v["retry_gaps"])
        s.message_channel = v["message_channel"]
        s.weather_calls, s.weather_messages = v["weather_calls"], v["weather_messages"]
        if self.visits is not None:
            c = self.visits
            c.plan_from, c.plan_to = (_clock(x) for x in v["visit_hours"])
            c.bypass_window = self.modes_skip_hours and v.get("call_mode") in ("testing", "immediate")
            if s._get_setting("cfg:visit_delay_min") is not None:
                c.call_delay = timedelta(minutes=v["visit_delay_min"])
            if s._get_setting("cfg:advisory_delay_min") is not None:
                c.fpo_delay = timedelta(minutes=v["advisory_delay_min"])
            if s._get_setting("cfg:spray_delay_min") is not None:
                c.spray_delay = None if v["spray_delay_min"] < 0 else timedelta(minutes=v["spray_delay_min"])
            if fast:
                c.retry_gaps = (3, 3)
                c.failure_retry_gaps = (3,)
            else:
                from .visits import FAILURE_RETRY_GAPS_MIN
                c.retry_gaps = tuple(v["retry_gaps"])
                c.failure_retry_gaps = FAILURE_RETRY_GAPS_MIN
            c.max_attempts = s.settings.max_attempts
            c.one_way = v.get("conversation") == "one_way"
            if s._get_setting("cfg:evening_call") is not None:   # else what GATE0_EVENING_CALL_AT says
                c.evening_at = _clock(v["evening_call"]) if v.get("evening_call") else None
            c.calls_off = {k for k in TRUST_AI if not v[k.rstrip("s") + "_calls"]}
            c.messages_off = {k for k in TRUST_AI if not v[k.rstrip("s") + "_messages"]}
        if self.bills is not None and (
            s._get_setting("cfg:fpo_followup_min") is not None or s._get_setting("cfg:fpo_retry_min") is not None
        ):
            self.bills.followup_delay_min = v["fpo_followup_min"]
            self.bills.followup_retry_min = v["fpo_retry_min"]
        if self.pre is not None:
            self.pre.open, self.pre.close = (_clock(x) for x in v["soil_hours"])

    def _after(self, changed: list[str], new: dict) -> None:
        """Calls and messages already waiting follow the new hours; a call type that is resumed goes on."""
        if self.visits is not None:
            if "visit_hours" in changed or "call_mode" in changed:
                self.visits.fit_waiting()
            if any(k in changed for k in DELAYS) or "call_mode" in changed:
                self.visits.reschedule_delays()
            if any(n in changed and new[n] for n in SWITCHES[2:]):        # a call or message switched on again
                self.visits.resume_paused()
        if self.bills is not None and any(k in changed for k in BILL_DELAYS):
            self.bills.set_followup_delays(new["fpo_followup_min"], new["fpo_retry_min"])
        if self.pre is not None and "soil_hours" in changed:
            self.pre.fit_waiting()

    def _skip_today(self, old: str, new: str) -> None:
        """A daily time moved to one already past starts tomorrow: saving a setting must never ring everybody at once."""
        s, now = self.service, self.service._now()
        today = now.date().isoformat()
        if _clock(new) <= now.time() < _clock(old) and s._get_setting("last_auto_run_date") != today:
            s._set_setting("last_auto_run_date", today)

    # -- the page --------------------------------------------------------------------------------------------------------
    def page(self, can_edit: bool) -> dict:
        v, s = self.values(), self.service
        if not can_edit:
            v["contacts"] = [{**c, "email": ""} for c in v["contacts"]]
        try:
            people = [o["owner"] for o in s.state_store.eligible_owners() if o["role"] in ("agronomist", "fpo_operator")]
        except Exception:
            people = []
        return {"values": v, "defaults": self.defaults, "can_edit": can_edit, "people": people, "history": self.history(),
                "limits": {**{k: list(h[1:]) for k, h in HOURS.items()}, "gap": [MIN_GAP, MAX_GAP], "delay": [MIN_DELAY_MIN, MAX_DELAY_MIN], "spray_delay": [MIN_SPRAY_MIN, MAX_DELAY_MIN]},
                "email_ready": bool(getattr(s.mailer, "live", False)), "email_test_mode": bool(s.mail_test_to),
                "whatsapp_ready": bool(getattr(s.whatsapp, "live", False)), "soil_ready": bool(self.pre and self.pre.sender),
                "notices": self._notices(), "modes_skip_hours": self.modes_skip_hours,
                "one_way_ready": bool(self.visits is not None and self.visits.one_way_ready)}

    def _notices(self) -> dict:
        with self.service.lock:
            got = dict(self.service.db.execute("SELECT status, COUNT(*) FROM escalation_notices GROUP BY status").fetchall())
        return {"sent": got.get("sent", 0), "failed": got.get("failed", 0), "waiting": got.get("pending", 0)}

    # -- telling people about escalations ------------------------------------------------------------------------------
    def alerted(self, kind: str, farmer_id: str, text: str) -> None:
        """A note for the team was made. The kinds in ALERTS need a person and have no case of their own."""
        if kind in ALERTS:
            self.escalated(f"alert:{kind}:{farmer_id}:{self._stamp()}", farmer_id, "agronomy", text)

    def escalated(self, ref: str, farmer_id: str, kind: str, reason: str, owner: str = "") -> int:
        """Something needs a person. ref: unique per escalation. Returns how many people will be told. Never raises."""
        try:
            v = self.values()
            if not v["notify_on"]:
                return 0
            technical = kind != "agronomy" and bool(_TECHNICAL.search(reason or ""))
            if technical and v["notify_level"] != "all":
                return 0
            if farmer_id and self.service._simulated(farmer_id):
                reason = f"(demo farmer) {reason}"
            owner = owner or self._agronomist(farmer_id)
            told = [c for c in v["contacts"]
                    if c["gets"] == "all" or (c["gets"] == "own" and owner and _who(c["name"]) == _who(owner))]
            told = told or [c for c in v["contacts"] if c["gets"] == "backup"]
            n = 0
            with self.service.lock:
                for c in told:
                    key = hashlib.sha256(f"{ref}|{c['email']}".encode()).hexdigest()[:24]
                    n += self.service.db.execute(
                        "INSERT OR IGNORE INTO escalation_notices(notice_id, farmer_id, owner, reason, name, email, status, "
                        "tries, note, at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (key, farmer_id, owner[:80], (reason or "")[:300], c["name"], c["email"], "pending", 0, "", self._stamp())).rowcount
                self.service.db.commit()
            if n and self.background:
                threading.Thread(target=self.deliver, daemon=True).start()
            return n
        except Exception:
            return 0                                        # a notice problem never disturbs a call

    def _agronomist(self, farmer_id: str) -> str:
        if not farmer_id:
            return ""
        owner = self.service.state_store.resolve_auto_owner(farmer_id, escalation_kind="agronomy")[0]
        if not owner and self.visits is not None:
            with self.service.lock:
                r = self.service.db.execute("SELECT agronomist FROM visit_calls WHERE farmer_id=? AND agronomist<>'' "
                                            "ORDER BY received_at DESC LIMIT 1", (farmer_id,)).fetchone()
            owner = (r[0] if r else "") or ""
        return owner

    def deliver(self) -> int:
        """Sends the notices that are waiting. Runs on every tick too, so one that failed is tried again."""
        if not self._sending.acquire(blocking=False):
            return 0
        try:
            sent = 0
            while True:
                old = (self.service._now() - timedelta(minutes=5)).isoformat(timespec="seconds")
                with self.service.lock:
                    rows = self.service.db.execute(
                        "SELECT notice_id, farmer_id, owner, reason, name, email, tries FROM escalation_notices "
                        "WHERE status='pending' AND (tries=0 OR at<?) ORDER BY at LIMIT 20", (old,)).fetchall()
                if not rows:
                    return sent
                for nid, fid, owner, reason, name, email, tries in rows:
                    status, note = "sent", ""
                    try:
                        self._mail(name, email, *self._text(name, fid, owner, reason))
                    except Exception as exc:                # never the address: the kind of problem only
                        note = str(getattr(exc, "safe_text", "") or type(exc).__name__)[:80]
                        status = "failed" if tries + 1 >= MAX_TRIES else "pending"
                    with self.service.lock:
                        self.service.db.execute("UPDATE escalation_notices SET status=?, tries=?, note=?, at=? WHERE notice_id=?",
                                                (status, tries + 1, note, self._stamp(), nid))
                        self.service.db.commit()
                    sent += status == "sent"
                    if status == "failed":
                        self.service._alert("message_failed", fid or "", f"An escalation email could not be sent ({note}).")
        finally:
            self._sending.release()

    def _text(self, name: str, fid: str, owner: str, reason: str) -> tuple[str, str]:
        farmer, place = self._farmer(fid)
        body = (f"Hello {name},\n\nA farmer needs a person's help.\n\n"
                f"Farmer: {farmer or 'unknown'}" + (f", {place}" if place else "") + f"\nWhat happened: {reason or 'see the call'}\n"
                + (f"Agronomist: {owner}\n" if owner else "")
                + "\nPlease open Agrythm Connect, find the farmer in Call Logs and take it from there.\n\nAgrythm Connect")
        return f"Needs your help: {farmer or 'a farmer'}", body

    def _farmer(self, fid: str) -> tuple[str, str]:
        with self.service.lock:
            r = self.service.db.execute("SELECT name, village FROM dash_farmers WHERE farmer_id=?", (fid,)).fetchone()
            if not r and self.visits is not None:
                r = self.service.db.execute("SELECT farmer_name, '' FROM visit_calls WHERE farmer_id=? AND farmer_name<>'' "
                                            "ORDER BY received_at DESC LIMIT 1", (fid,)).fetchone()
        return (r[0] or fid, r[1] or "") if r else (fid, "")

    def _mail(self, name: str, email: str, subject: str, body: str) -> None:
        test_to = self.service.mail_test_to
        self.service.mailer.send(test_to or email, f"[Test, for {name}] {subject}" if test_to else subject, body)

    def test_email(self, email: str) -> dict:
        """A sample to one person on the saved list."""
        c = next((c for c in self.values()["contacts"] if c["email"] == str(email or "").strip().lower()), None)
        if c is None:
            raise ValueError("Save the list first, then send a test")
        if not getattr(self.service.mailer, "live", False):
            raise ValueError("Email is not set up on the server yet")
        try:
            self._mail(c["name"], c["email"], "Test from Agrythm Connect",
                       f"Hello {c['name']},\n\nThis is a test. You will get an email like this when a farmer needs a "
                       "person's help.\n\nAgrythm Connect")
        except Exception as exc:
            why = str(getattr(exc, "safe_text", "") or type(exc).__name__)[:80]
            raise ValueError(f"The email could not be sent ({why})") from None
        return {"sent": True, "test_mode": bool(self.service.mail_test_to)}
