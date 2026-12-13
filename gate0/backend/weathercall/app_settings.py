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
          "retry_gaps": "Wait between tries", "weather_calls": "Weather calls", "weather_messages": "Weather messages",
          "visit_calls": "Visit calls", "visit_messages": "Visit messages", "advisory_calls": "Advisory calls",
          "advisory_messages": "Advisory messages",
          "message_channel": "Messages to farmers", "notify_on": "Escalation emails", "notify_level": "Escalations to email",
          "contacts": "People told about escalations"}
CHANNELS = ("whatsapp_email", "whatsapp", "email")
SWITCHES = ("weather_calls", "weather_messages", "visit_calls", "visit_messages", "advisory_calls", "advisory_messages")
TRUST_AI = ("visits", "advisory")
LEVELS = ("farmer", "all")                  # farmer: the farmer needs a person; all: also calls that failed technically
GETS = ("own", "all", "backup")             # own: their own farmers; backup: only when nobody else is told
MAX_CONTACTS, MAX_TRIES = 20, 3
MIN_GAP, MAX_GAP = 10, 240                  # minutes between two tries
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
    def __init__(self, service, background: bool = True):
        self.service, self.background = service, background
        self.visits = self.pre = None
        self._saving, self._sending = threading.Lock(), threading.Lock()
        self.defaults = {
            "weather_hours": _hours(service.call_from, service.call_to), "weather_time": service.daily_time.strftime("%H:%M"),
            "attempts": min(3, max(1, service.settings.max_attempts)), "retry_gaps": list(service.retry_gaps),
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
        self.defaults.update(visit_hours=_hours(visits.plan_from, visits.plan_to), **{f"{k}_{x}": True for k in ("visit", "advisory") for x in ("calls", "messages")})
        self._apply()

    def bind_pre(self, pre) -> None:
        self.pre = pre
        self.defaults["soil_hours"] = _hours(pre.open, pre.close)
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
        if name in SWITCHES or name == "notify_on":
            if not isinstance(v, bool):
                raise ValueError(f"{label}: on or off")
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
            clean = {name: self._clean(name, v) for name, v in changes.items()}
            new = {**old, **clean}
            if not _clock(new["weather_hours"][0]) <= _clock(new["weather_time"]) <= _clock(new["weather_hours"][1]):
                raise ValueError("The daily weather call time must be inside the weather call hours")
            if new["notify_on"] and not new["contacts"]:
                raise ValueError("Add at least one person before switching escalation emails on")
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
        if isinstance(v, bool):
            return "on" if v else "off"
        return {"whatsapp_email": "WhatsApp, then email", "whatsapp": "WhatsApp only", "email": "Email only",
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
        s.retry_gaps, s.message_channel = tuple(v["retry_gaps"]), v["message_channel"]
        s.weather_calls, s.weather_messages = v["weather_calls"], v["weather_messages"]
        if self.visits is not None:
            c = self.visits
            c.plan_from, c.plan_to = (_clock(x) for x in v["visit_hours"])
            c.retry_gaps, c.max_attempts = s.retry_gaps, s.settings.max_attempts
            c.calls_off = {k for k in TRUST_AI if not v[k.rstrip("s") + "_calls"]}
            c.messages_off = {k for k in TRUST_AI if not v[k.rstrip("s") + "_messages"]}
        if self.pre is not None:
            self.pre.open, self.pre.close = (_clock(x) for x in v["soil_hours"])

    def _after(self, changed: list[str], new: dict) -> None:
        """Calls and messages already waiting follow the new hours; a call type that is resumed goes on."""
        if self.visits is not None:
            if "visit_hours" in changed:
                self.visits.fit_waiting()
            if any(n in changed and new[n] for n in SWITCHES[2:]):        # a call or message switched on again
                self.visits.resume_paused()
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
                "limits": {**{k: list(h[1:]) for k, h in HOURS.items()}, "gap": [MIN_GAP, MAX_GAP]},
                "email_ready": bool(getattr(s.mailer, "live", False)), "email_test_mode": bool(s.mail_test_to),
                "whatsapp_ready": bool(getattr(s.whatsapp, "live", False)), "soil_ready": bool(self.pre and self.pre.sender),
                "notices": self._notices()}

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
