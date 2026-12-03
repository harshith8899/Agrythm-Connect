"""Mock Trust AI: a stand-in for the real Trust AI application, with made-up demo data.

It exists so Connect's event handling, context use, Sarvam call routing and outcome write-back can be built and tuned
before the real Trust AI API is available. When the real API arrives, Connect points at it instead (TRUST_AI_BASE_URL)
and this app is dropped. Nothing here is part of the product.

What it does
- Serves the demo farmers (demo_data.json): farmer and land record, farm, weather setup, crop cycle, basal inputs, seed
  treatment, sprays and irrigation, plus today's weather for the farm from Open-Meteo.
- Lets the agronomist mark a field visit complete. That records the visit and sends a signed 'visit_completed' event to
  Connect (CONNECT_EVENTS_URL), the trigger for call 01 (visit acknowledgement).
- Gives Connect the farmer's context (GET /api/v1/context/{farmer_id}) and receives Connect's call outcome
  (POST /api/v1/outcomes), which the dashboard then shows on the farmer's timeline.

Settings (environment, or mock-trust-ai/.env which git ignores)
  MOCK_TRUST_AI_PORT       default 8090
  CONNECT_EVENTS_URL       where events go, e.g. http://127.0.0.1:8000/api/trust-ai/events
  TRUST_AI_WEBHOOK_SECRET  shared with Connect: events are signed with it (HMAC-SHA256 of the body)
  TRUST_AI_TOKEN           shared with Connect: Connect sends it as a Bearer token on /api/v1/ calls (optional locally)

Phone numbers are never in demo_data.json. Numbers set on the dashboard, farmers added there and each farmer's 'own data'
are kept in data/state.json (git ignores it).

Default data and own data
- Every farmer shows the default demo data. 'Own data' switches one farmer to values typed on the dashboard (language,
  village, crop, agronomist and so on, OWN_FIELDS below); switching it off shows the defaults again, the typed values kept.
- A farmer added on the dashboard (name, village, district, phone, language, consent) starts as a copy of the first demo
  farmer's records with their own name, place and a new crop cycle id.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
import unicodedata
import uuid
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
IST = timezone(timedelta(hours=5, minutes=30))
OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
LANGUAGES = ("kn", "hi", "te", "en")

# What 'own data' can change: (path in the farmer record, label, kind). The call uses language, village, crop and agronomist.
OWN_FIELDS = [
    ("language", "Call language", "language"),
    ("location.village", "Village", "text"), ("location.district", "District", "text"),
    ("location.survey_no", "Survey no.", "text"),
    ("farm.area_acres", "Area (acres)", "number"), ("farm.land_type", "Land type", "text"), ("farm.soil_type", "Soil", "text"),
    ("crop_cycle.crop", "Crop", "text"), ("crop_cycle.variety", "Variety", "text"),
    ("crop_cycle.establishment_method", "Establishment method", "text"),
    ("crop_cycle.actual_planting_date", "Actual planting date", "date"), ("crop_cycle.stage", "Crop stage", "text"),
    ("team.agronomist", "Agronomist", "text"),
]
_OWN = {k: kind for k, _, kind in OWN_FIELDS}


def _plain(text) -> str:
    """Lower case without accents: Open-Meteo writes 'Bīdar District', people type 'Bidar'."""
    return unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode().lower().strip()


def _set_path(record: dict, path: str, value) -> None:
    *parents, leaf = path.split(".")
    for k in parents:
        record = record.setdefault(k, {})
    record[leaf] = value


def _get_path(record: dict, path: str):
    for k in path.split("."):
        record = (record or {}).get(k) if isinstance(record, dict) else None
    return record


def clean_own_value(kind: str, value) -> object:
    v = str(value if value is not None else "").strip()[:80]
    if kind == "language":
        if v not in LANGUAGES:
            raise ValueError("language must be one of kn, hi, te, en")
    elif kind == "number":
        try:
            n = float(v)
        except ValueError:
            raise ValueError("area must be a number") from None
        if not 0 < n < 10000:
            raise ValueError("area must be between 0 and 10000 acres")
        return n
    elif kind == "date" and v:
        datetime.strptime(v, "%Y-%m-%d")                    # raises ValueError for a bad date
    elif kind == "text" and re.search(r"\d{10}", v):
        raise ValueError("no phone numbers in farm details")
    return v


def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def mask_phone(phone: str) -> str:
    return ("******" + phone[-4:]) if phone else ""


def clean_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if digits and len(digits) != 10:
        raise ValueError("phone number must have 10 digits")
    return digits


class MockTrustAI:
    def __init__(self, data_path: Path = HERE / "demo_data.json", state_path: Path = HERE / "data" / "state.json",
                 env: dict | None = None, opener=urllib.request.urlopen, now=None, background: bool = True):
        e = env if env is not None else os.environ
        self.demo = {f["farmer_id"]: f for f in json.loads(Path(data_path).read_text(encoding="utf-8"))["farmers"]}
        self.state_path = Path(state_path)
        self.events_url = (e.get("CONNECT_EVENTS_URL") or "").strip()
        self.secret = (e.get("TRUST_AI_WEBHOOK_SECRET") or "").strip()
        self.token = (e.get("TRUST_AI_TOKEN") or "").strip()
        self.call_mode = (e.get("MOCK_CALL_MODE") or "").strip()     # shown on the dashboard; set by run_demo.py
        self._open, self._now, self.background = opener, now or (lambda: datetime.now(IST)), background
        self.lock = threading.Lock()
        self._weather_cache: dict[str, tuple[datetime, dict]] = {}
        self.state = self._load_state()

    # -- local state (phones set on the dashboard, visits, events, outcomes) -----------------------------------------
    def _load_state(self) -> dict:
        try:
            s = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            s = {}
        for k in ("phones", "visits", "events", "outcomes", "added", "own_data"):
            s.setdefault(k, {} if k in ("phones", "added", "own_data") else [])
        return s

    def _save_state(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.state_path)

    def _stamp(self) -> str:
        return self._now().isoformat(timespec="seconds")

    # -- farmers: demo, added on the dashboard, and own data ------------------------------------------------------------
    @property
    def farmers(self) -> dict:
        """Every farmer as Trust AI would show them now: own data applied where it is switched on."""
        with self.lock:
            ids = list(self.demo) + [i for i in self.state["added"] if i not in self.demo]
        return {fid: self._effective(fid) for fid in ids}

    def _effective(self, fid: str) -> dict | None:
        with self.lock:
            base = self.demo.get(fid) or self.state["added"].get(fid)
            own = deepcopy(self.state["own_data"].get(fid) or {})
        if not base:
            return None
        f = deepcopy(base)
        if own.get("enabled"):
            for path, value in (own.get("values") or {}).items():
                if path in _OWN and value not in ("", None):
                    _set_path(f, path, value)
        return f

    def add_farmer(self, name: str, village: str, district: str = "", phone: str = "", language: str = "kn",
                   consent: bool = False) -> dict:
        """A farmer typed on the dashboard. Their other records start as a copy of the first demo farmer's."""
        name, village, district = (str(x or "").strip()[:60] for x in (name, village, district))
        if not name or not village:
            raise ValueError("name and village are required")
        if re.search(r"\d", name):
            raise ValueError("a name must not contain digits")
        if language not in LANGUAGES:
            raise ValueError("language must be one of kn, hi, te, en")
        digits = clean_phone(phone)
        with self.lock:                                  # never reuse an id: a removed farmer's history must not carry over
            used = set(self.demo) | set(self.state["added"]) | {e.get("farmer_id") for e in self.state["events"]}                 | {v.get("farmer_id") for v in self.state["visits"]}
            n = len(self.demo) + 1
            while f"TA-F{n:03d}" in used:
                n += 1
        fid = f"TA-F{n:03d}"
        f = deepcopy(next(iter(self.demo.values())))
        f.update({"farmer_id": fid, "name": name, "language": language, "consent": bool(consent), "active": True, "added": True})
        f["location"].update({"village": village, "district": district or f["location"]["district"], "taluk": ""})
        f["land_record"].update({"owner_name": name, "source": "Added on the mock dashboard (default records copied)"})
        f["farm"]["plot_id"] = f"TA-P{n:03d}"
        f["crop_cycle"]["cycle_id"] = f"TA-C{n:03d}"
        if f.get("prescription"):
            f["prescription"]["prescription_id"] = f"RX-{n:03d}"
        f["weather_setup"]["weather_station"] = None
        point = self._geocode(village, district)
        if point:
            f["farm"]["lat"], f["farm"]["lon"] = point
            f["farm"]["gps_note"] = "village centre (Open-Meteo geocoding)"
        else:
            f["farm"]["gps_note"] = "demo farm's GPS: village not found"
        with self.lock:
            self.state["added"][fid] = f
            if digits:
                self.state["phones"][fid] = digits
            self._save_state()
        return {"farmer_id": fid, "name": name}

    def remove_farmer(self, fid: str) -> dict:
        with self.lock:
            if fid not in self.state["added"]:
                raise KeyError(fid)                      # demo farmers cannot be removed
            del self.state["added"][fid]
            self.state["phones"].pop(fid, None)
            self.state["own_data"].pop(fid, None)
            self._save_state()
        return {"removed": fid}

    def set_own_data(self, fid: str, enabled: bool, values: dict | None = None) -> dict:
        if fid not in self.demo and fid not in self.state["added"]:
            raise KeyError(fid)
        clean = {}
        for path, value in (values or {}).items():
            if path in _OWN:
                clean[path] = clean_own_value(_OWN[path], value) if str(value or "").strip() else ""
        with self.lock:
            own = self.state["own_data"].setdefault(fid, {"enabled": False, "values": {}})
            own["enabled"] = bool(enabled)
            if values is not None:
                own["values"] = {k: v for k, v in clean.items() if v != ""}
            self._save_state()
            return deepcopy(own)

    def _geocode(self, village: str, district: str) -> tuple[float, float] | None:
        q = urllib.parse.urlencode({"name": village, "count": 10, "language": "en", "format": "json", "countryCode": "IN"})
        try:
            with self._open(urllib.request.Request(f"{GEOCODE}?{q}", headers={"User-Agent": "mock-trust-ai/1.0"}), timeout=10) as r:
                results = json.load(r).get("results") or []
        except Exception:
            return None
        d = _plain(district)
        best = next((x for x in results if d and d in _plain(f"{x.get('admin2', '')} {x.get('admin3', '')}")), None)
        best = best or (results[0] if results and not d else None)
        return (round(float(best["latitude"]), 4), round(float(best["longitude"]), 4)) if best else None

    # -- what the dashboard reads ----------------------------------------------------------------------------------
    def _days_after_planting(self, f: dict) -> int | None:
        try:
            planted = datetime.fromisoformat(f["crop_cycle"]["actual_planting_date"]).date()
        except (KeyError, ValueError):
            return None
        return (self._now().date() - planted).days

    def summaries(self) -> list[dict]:
        out = []
        for fid, f in self.farmers.items():
            out.append({"farmer_id": fid, "name": f["name"], "village": f["location"]["village"],
                        "survey_no": f["location"]["survey_no"], "crop": f["crop_cycle"]["crop"],
                        "cycle_id": f["crop_cycle"]["cycle_id"], "has_phone": bool(self.state["phones"].get(fid)),
                        "added": bool(f.get("added")), "own_data": bool((self.state["own_data"].get(fid) or {}).get("enabled")),
                        "last_visit": next((v["completed_at"] for v in reversed(self.state["visits"]) if v["farmer_id"] == fid), "")})
        return out

    def farmer(self, fid: str) -> dict | None:
        f = self._effective(fid)
        if not f:
            return None
        with self.lock:
            own = deepcopy(self.state["own_data"].get(fid) or {"enabled": False, "values": {}})
            visits = [v for v in self.state["visits"] if v["farmer_id"] == fid]
            events = [ev for ev in self.state["events"] if ev["farmer_id"] == fid]
            outcomes = [o for o in self.state["outcomes"] if o.get("farmer_id") == fid]
            phone = self.state["phones"].get(fid, "")
        defaults = self.demo.get(fid) or self.state["added"].get(fid)
        own_fields = [{"path": p, "label": label, "kind": kind, "default": _get_path(defaults, p),
                       "value": own["values"].get(p, "")} for p, label, kind in OWN_FIELDS]
        return {**f, "phone_masked": mask_phone(phone), "days_after_planting": self._days_after_planting(f),
                "own_data": {"enabled": bool(own.get("enabled")), "fields": own_fields}, "added": bool(f.get("added")),
                "visits": visits[::-1], "events": events[::-1], "outcomes": outcomes[::-1]}

    def set_phone(self, fid: str, phone: str) -> dict:
        if fid not in self.demo and fid not in self.state["added"]:
            raise KeyError(fid)
        digits = clean_phone(phone)
        with self.lock:
            if digits:
                self.state["phones"][fid] = digits
            else:
                self.state["phones"].pop(fid, None)
            self._save_state()
        return {"farmer_id": fid, "phone_masked": mask_phone(digits)}

    def weather(self, fid: str) -> dict:
        """Today and the next 2 days at the farm's GPS point (Open-Meteo, best_match model). Cached for 30 minutes."""
        f = self._effective(fid)
        if not f:
            raise KeyError(fid)
        cached = self._weather_cache.get(fid)
        if cached and self._now() - cached[0] < timedelta(minutes=30) and (cached[1].get("lat"), cached[1].get("lon")) == (f["farm"]["lat"], f["farm"]["lon"]):
            return cached[1]
        q = urllib.parse.urlencode({
            "latitude": f["farm"]["lat"], "longitude": f["farm"]["lon"], "timezone": "Asia/Kolkata", "forecast_days": 3,
            "models": f.get("weather_setup", {}).get("model", "best_match"),
            "daily": "temperature_2m_min,temperature_2m_max,precipitation_probability_max,precipitation_sum,wind_speed_10m_max,relative_humidity_2m_mean"})
        try:
            with self._open(urllib.request.Request(f"{OPEN_METEO}?{q}", headers={"User-Agent": "mock-trust-ai/1.0"}), timeout=15) as r:
                d = json.load(r).get("daily", {})
        except Exception as exc:
            return {"available": False, "error": type(exc).__name__}
        days = [{"date": d["time"][i], "temp_min": d["temperature_2m_min"][i], "temp_max": d["temperature_2m_max"][i],
                 "rain_chance": d["precipitation_probability_max"][i], "rain_mm": d["precipitation_sum"][i],
                 "wind_max": d["wind_speed_10m_max"][i], "humidity": d.get("relative_humidity_2m_mean", [None] * 3)[i]}
                for i in range(len(d.get("time", [])))]
        out = {"available": True, "source": "Open-Meteo", "model": f.get("weather_setup", {}).get("model", "best_match"),
               "fetched_at": self._stamp(), "lat": f["farm"]["lat"], "lon": f["farm"]["lon"], "days": days,
               "weather_station": f.get("weather_setup", {}).get("weather_station")}
        self._weather_cache[fid] = (self._now(), out)
        return out

    # -- the trigger: the agronomist completes a visit -------------------------------------------------------------
    def complete_visit(self, fid: str, agronomist: str = "", observations: str = "") -> dict:
        f = self._effective(fid)
        if not f:
            raise KeyError(fid)
        now = self._stamp()
        visit = {"visit_id": "V-" + uuid.uuid4().hex[:8].upper(), "farmer_id": fid, "cycle_id": f["crop_cycle"]["cycle_id"],
                 "agronomist": (agronomist or f["team"]["agronomist"]).strip()[:60], "observations": observations.strip()[:1000],
                 "completed_at": now}
        event = {"event_id": "EV-" + uuid.uuid4().hex[:12].upper(), "type": "visit_completed", "occurred_at": now,
                 "farmer_id": fid, "cycle_id": visit["cycle_id"], "visit_id": visit["visit_id"],
                 "agronomist_name": visit["agronomist"], "delivery": "pending", "delivery_note": ""}
        with self.lock:
            self.state["visits"].append(visit)
            self.state["events"].append(event)
            self._save_state()
        self._deliver_later(event["event_id"])
        return {"visit": visit, "event": event}

    def send_advisory(self, fid: str) -> dict:
        """The farmer's approved prescription is ready: sends a signed 'prescription_approved' event to Connect, which calls
        the farmer with the advisory agent and reads the prescription out."""
        f = self._effective(fid)
        if not f:
            raise KeyError(fid)
        rx = f.get("prescription") or {}
        if rx.get("status") != "approved" or not rx.get("items"):
            raise ValueError("this farmer has no approved prescription")
        now = self._stamp()
        event = {"event_id": "EV-" + uuid.uuid4().hex[:12].upper(), "type": "prescription_approved", "occurred_at": now,
                 "farmer_id": fid, "cycle_id": f["crop_cycle"]["cycle_id"], "prescription_id": rx["prescription_id"],
                 "visit_id": "", "agronomist_name": rx.get("approved_by") or f["team"]["agronomist"],
                 "delivery": "pending", "delivery_note": ""}
        with self.lock:
            self.state["events"].append(event)
            self._save_state()
        self._deliver_later(event["event_id"])
        return {"event": event}

    def resend(self, event_id: str) -> dict:
        with self.lock:
            ev = next((e for e in self.state["events"] if e["event_id"] == event_id), None)
        if not ev:
            raise KeyError(event_id)
        self._deliver_later(event_id)
        return {"event_id": event_id, "delivery": "pending"}

    def _deliver_later(self, event_id: str) -> None:
        if self.background:
            threading.Thread(target=self.deliver, args=(event_id,), daemon=True).start()
        else:
            self.deliver(event_id)

    def deliver(self, event_id: str) -> str:
        """Sends the event to Connect, signed. Records 'delivered', 'failed' or 'not sent' with a short reason."""
        with self.lock:
            ev = next((e for e in self.state["events"] if e["event_id"] == event_id), None)
        if not ev:
            return "unknown event"
        payload = {k: ev.get(k, "") for k in ("event_id", "type", "occurred_at", "farmer_id", "cycle_id", "visit_id",
                                              "prescription_id", "agronomist_name")}
        if not self.events_url:
            status, note = "not sent", "CONNECT_EVENTS_URL is not set"
        elif not self.secret:
            status, note = "not sent", "TRUST_AI_WEBHOOK_SECRET is not set"
        else:
            body = json.dumps(payload).encode()
            req = urllib.request.Request(self.events_url, data=body, method="POST",
                                         headers={"Content-Type": "application/json", "X-TrustAI-Signature": sign(self.secret, body)})
            try:
                with self._open(req, timeout=20) as r:
                    status, note = "delivered", f"HTTP {r.status}"
            except urllib.error.HTTPError as exc:
                status, note = "failed", f"HTTP {exc.code}"
            except Exception as exc:
                status, note = "failed", type(exc).__name__
        with self.lock:
            ev["delivery"], ev["delivery_note"], ev["delivered_at"] = status, note, self._stamp()
            self._save_state()
        return status

    # -- the API Connect uses ----------------------------------------------------------------------------------------
    def authorized(self, header: str) -> bool:
        if not self.token:
            return True
        sent = header[7:].strip() if header.lower().startswith("bearer ") else ""
        return bool(sent) and hmac.compare_digest(sent.encode(), self.token.encode())

    def context(self, fid: str) -> dict | None:
        """Everything Connect may use for a call, for this farmer's current crop cycle. The only place the phone leaves."""
        f = self._effective(fid)
        if not f:
            return None
        with self.lock:
            phone = self.state["phones"].get(fid, "")
            last_visit = next((v for v in reversed(self.state["visits"]) if v["farmer_id"] == fid), None)
        return {"farmer": {"farmer_id": fid, "name": f["name"], "language": f["language"], "phone": phone,
                           "consent": f["consent"], "active": f["active"]},
                "location": f["location"], "farm": f["farm"], "crop_cycle": f["crop_cycle"], "team": f["team"],
                "prescription": f.get("prescription"),
                "last_visit": last_visit, "context_version": self._stamp()}

    def record_outcome(self, data: dict) -> dict:
        """Connect's result for one call. Kept and shown on the farmer's timeline. Phone numbers are refused."""
        if not isinstance(data, dict) or not data.get("farmer_id") or not data.get("event_id"):
            raise ValueError("farmer_id and event_id are required")
        text = " ".join(str(data.get(k) or "") for k in ("summary", "farmer_issue", "next_action"))
        if re.search(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)", text):
            raise ValueError("an outcome must not carry a phone number")
        row = {k: data.get(k) for k in ("event_id", "cycle_id", "farmer_id", "call_type", "status", "outcome",
                                        "acknowledged", "farmer_issue", "callback_time", "summary", "next_action",
                                        "call_id", "at")}
        row["received_at"] = self._stamp()
        with self.lock:
            self.state["outcomes"] = [o for o in self.state["outcomes"] if o.get("event_id") != row["event_id"]] + [row]
            self._save_state()
        return {"ok": True}
