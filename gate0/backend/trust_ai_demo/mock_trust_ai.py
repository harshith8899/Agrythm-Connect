"""Mock Trust AI: a stand-in for the real Trust AI application, with made-up demo farmers.

It exists so Agrythm Connect's event handling, context use, Sarvam call routing and outcome write-back can be built and
tuned before the real Trust AI API is available. When the real API arrives, Agrythm Connect points at it instead
(TRUST_AI_BASE_URL) and this app is dropped. Nothing here is part of the product.

Where the data lives (ACK-105)
- In Agrythm Connect's own farmer tables (ACK-104, gate0/backend/weathercall/adapters/farm_data.py): farmers, farms,
  crop_cycles, crop_inputs, visits and advisories. The mock reads and writes only those, in the database file it is given
  (run_demo.py gives it the same local file Agrythm Connect uses). Nothing is kept in local JSON files any more.
- demo_data.json is only the seed: each demo farmer missing from the tables is added once, marked as demo. Edits made on
  the dashboard are never overwritten by the seed.
- A data/state.json from before ACK-105 is imported once (team phones, visits, events, outcomes) and renamed.
- Two mock-only tables keep what only Trust AI itself would hold: the events it sent and the outcomes it received.

What it does
- Shows each farmer's records (farmer and land record, farm, weather at the farm, crop cycle, inputs, sprays, irrigation).
- Add or edit a farmer (an added farmer is real: real calls, any mobile number, consent needed; the demo
  farmers are simulated and never get a phone), mark a field visit done (sends a signed
  'visit_completed' event to Agrythm Connect), and write, approve and send the advisory ('prescription_approved').
- Gives Agrythm Connect the farmer's context (GET /api/v1/context/{farmer_id}) and receives the call outcome.

Settings (environment, or mock-trust-ai/.env which git ignores)
  MOCK_TRUST_AI_PORT       default 8090
  MOCK_DB                  the database (default mock-trust-ai/data/connect-demo.db, the file run_demo.py uses)
  CONNECT_EVENTS_URL       where events go, e.g. http://127.0.0.1:8000/api/trust-ai/events
  TRUST_AI_WEBHOOK_SECRET  shared with Agrythm Connect: events are signed with it (HMAC-SHA256 of the body)
  TRUST_AI_TOKEN           shared with Agrythm Connect: sent as a Bearer token on /api/v1/ calls (optional locally)
  TEAM_TEST_PHONES         no longer used for farmer phones (4 Dec 2026): demo farmers are simulated, added ones are real
                           GATE0_VISIT_TEST_PHONE counts as one too.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sys
import threading
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import urllib.parse

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent                     # gate0/backend: Render sees only that folder (12 Dec 2026)
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from weathercall import db  # noqa: E402
from weathercall.adapters import farm_data as fd  # noqa: E402
from fpo_bills import FpoBillStore, normalize_unit  # noqa: E402
from field_notes_ai import polish_notes_with_gemini, validate_structured_notes  # noqa: E402
from weathercall.products import DOSE_LATER, missing_doses, product_name, tank_dose  # noqa: E402
from weathercall.call_script import ScriptError, blanks, day_words, text_language, translate_advice, translation_problem  # noqa: E402
from weathercall.consultation_text import LANGUAGE_NAMES  # noqa: E402
from weathercall import product_script  # noqa: E402
from weathercall.adapters import weatherapi  # noqa: E402
from product_names import ProductNames  # noqa: E402
from sheet_import import opens_once  # noqa: E402
from sheet_notes import GoogleSheet  # noqa: E402

ADVICE_MAX = 2000                # a whole call script fits (20 Dec 2026)
IST = timezone(timedelta(hours=5, minutes=30))
OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
POST_OFFICES = "https://api.postalpincode.in/postoffice/"       # India Post: a village name -> its district and state
LANGUAGES = ("kn", "hi", "te", "en")
# places the directories have wrong or spell differently: India Post still puts Zaheerabad in Medak (Harshith, 18 Dec 2026)
KNOWN_PLACES = {"zaheerabad": ("Sangareddy", "Telangana")}
DEFAULT_DB = HERE / "data" / "connect-demo.db"

# What the Edit farmer form can change: (table.column, label, kind). The call uses language, village, crop and agronomist.
EDIT_FIELDS = [
    ("farmers.name", "Name", "name"), ("farmers.language", "Call language", "language"),
    ("farmers.active", "Active", "bool"),   # consent is taken before a farmer is added: no box (MoM 13 Dec 2026)
    ("farmers.village", "Village", "text"), ("farmers.taluk", "Taluk", "text"), ("farmers.district", "District", "text"),
    ("farmers.state", "State", "text"), ("farmers.agronomist", "Agronomist", "text"),
    ("farmers.fpo_operator", "FPO operator", "text"),
    ("farms.survey_no", "Survey no.", "text"), ("farms.hissa_no", "Hissa no.", "text"),
    ("farms.recorded_area_acres", "Recorded area (acres)", "number"), ("farms.area_acres", "Area (acres)", "number"),
    ("farms.cultivated_acres", "Cultivated (acres)", "number"), ("farms.land_type", "Land type", "text"),
    ("farms.soil_type", "Soil", "text"), ("farms.irrigation_source", "Irrigation source", "text"),
    ("farms.irrigation_method", "Irrigation method", "text"), ("farms.lat", "GPS latitude", "lat"),
    ("farms.lon", "GPS longitude", "lon"),
    ("crop_cycles.season", "Season", "text"), ("crop_cycles.crop", "Crop", "text"), ("crop_cycles.variety", "Variety", "text"),
    ("crop_cycles.establishment_method", "Establishment method", "text"),
    ("crop_cycles.planned_planting_date", "Planned planting date", "date"),
    ("crop_cycles.actual_planting_date", "Actual planting date", "date"), ("crop_cycles.stage", "Crop stage", "text"),
    ("crop_cycles.seed_treatment", "Seed treatment", "text"),
]
_EDIT = {p: kind for p, _, kind in EDIT_FIELDS}

_MOCK_SCHEMA = """
-- mock only (dropped with the mock): what Trust AI itself would hold, the events it sent and the outcomes it received
CREATE TABLE IF NOT EXISTS mock_trust_ai_events(event_id TEXT PRIMARY KEY, farmer_id TEXT, at TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS mock_trust_ai_outcomes(event_id TEXT PRIMARY KEY, farmer_id TEXT, at TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS mock_advisory_meta(farmer_id TEXT PRIMARY KEY, diagnosis TEXT DEFAULT '', draft_observation TEXT DEFAULT '', updated_at TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS mock_fpo_orders(prescription_id TEXT PRIMARY KEY, farmer_id TEXT, at TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS mock_fpo_contacts(operator TEXT PRIMARY KEY, email TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS mock_settings(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS mock_agronomists(name TEXT PRIMARY KEY, added_at TEXT);
CREATE TABLE IF NOT EXISTS mock_fpos(name TEXT PRIMARY KEY, added_at TEXT);
"""
# an amount of a product, in the languages the advice is written in: "10 ml", "2 ಲೀಟರ್"
_AN_AMOUNT = re.compile(r"\d\s*(?:(?:ml|gms?|grams?|g|kgs?|litres?|liters?|ltrs?|l)\b|ಮಿಲಿ|ಗ್ರಾಂ|ಲೀಟರ್|ಕೆಜಿ|ಎಂಎಲ್|मिली|ग्राम|लीटर|किलो|मि\.?ली|మిల్లీ|మి\.?లీ|గ్రాము|లీటర|కిలో|ఎంఎల్)", re.I)
_PHONE_IN_TEXT = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)")


def _plain(text) -> str:
    """Lower case without accents: Open-Meteo writes 'Bīdar District', people type 'Bidar'."""
    return unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode().lower().strip()


def clean_value(kind: str, value) -> object:
    """One Edit farmer value, checked. Raises ValueError with a short reason."""
    if kind == "bool":
        return 1 if value in (True, 1, "1", "true", "on", "yes") else 0
    v = str(value if value is not None else "").strip()[:80]
    if kind == "name":
        if not v or re.search(r"\d", v):
            raise ValueError("a name is required and must not contain digits")
    elif kind == "language":
        if v not in LANGUAGES:
            raise ValueError("language must be one of kn, hi, te, en")
    elif kind in ("number", "lat", "lon"):
        if v == "":
            return None
        try:
            n = float(v)
        except ValueError:
            raise ValueError(f"{kind} must be a number") from None
        limit = {"number": (0, 10000), "lat": (-90, 90), "lon": (-180, 180)}[kind]
        if not limit[0] <= n <= limit[1]:
            raise ValueError(f"{kind} must be between {limit[0]} and {limit[1]}")
        return n
    elif kind == "date" and v:
        datetime.strptime(v, "%Y-%m-%d")                    # raises ValueError for a bad date
    elif kind == "text" and re.search(r"\d{10}", v):
        raise ValueError("no phone numbers in farm details")
    return v


def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def clean_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if digits and len(digits) != 10:
        raise ValueError("phone number must have 10 digits")
    return digits


def team_phones(env) -> set[str]:
    out = set()
    for raw in re.split(r"[,\s;]+", f"{env.get('TEAM_TEST_PHONES') or ''} {env.get('GATE0_VISIT_TEST_PHONE') or ''}"):
        try:
            d = clean_phone(raw)
        except ValueError:
            continue
        if d:
            out.add(d)
    return out


class ConnectApiError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _derive_connect_base(env: dict) -> str:
    explicit = (env.get("CONNECT_BASE_URL") or "").strip().rstrip("/")
    if explicit:
        return explicit
    ev_url = (env.get("CONNECT_EVENTS_URL") or "").strip()
    if ev_url:
        p = urllib.parse.urlparse(ev_url)
        if p.scheme and p.netloc:
            return f"{p.scheme}://{p.netloc}"
    return ""


class MockTrustAI:
    def __init__(self, db_target=None, data_path: Path = HERE / "demo_data.json",
                 state_path: Path = HERE / "data" / "state.json", env: dict | None = None,
                 opener=urllib.request.urlopen, now=None, background: bool = True,
                 ocr_fn=None, ai_notes_fn=None, reminder_interval_s: float = 30.0):
        e = env if env is not None else os.environ
        self._env = dict(e)
        self._ai_notes_fn = ai_notes_fn
        self.demo = {f["farmer_id"]: f for f in json.loads(Path(data_path).read_text(encoding="utf-8"))["farmers"]}
        self.target = str(db_target or e.get("MOCK_DB") or DEFAULT_DB)
        if not db.is_postgres(self.target):
            Path(self.target).parent.mkdir(parents=True, exist_ok=True)
        self.events_url = (e.get("CONNECT_EVENTS_URL") or "").strip()
        self.connect_base = _derive_connect_base(e)
        self.connect_token = (e.get("CONNECT_API_TOKEN") or "").strip()
        self.secret = (e.get("TRUST_AI_WEBHOOK_SECRET") or "").strip()
        self.token = (e.get("TRUST_AI_TOKEN") or "").strip()
        self.call_mode = (e.get("MOCK_CALL_MODE") or "").strip()     # shown on the dashboard; set by run_demo.py
        self.team = team_phones(e)
        self._open, self._now, self.background = opener, now or (lambda: datetime.now(IST)), background
        self.lock = threading.RLock()
        self._sqlite = self._pg = None
        self._stop_event = threading.Event()
        self.pre = None                                 # the Pre-onboarding page (weathercall/preonboarding.py), when wired in
        self.translate_fn = None                        # tests: (text, language) -> the translation, instead of Gemini
        self.script_fn = None                           # tests: (items, notes, language) -> the product script, instead of Gemini
        self._scripts: dict[str, str] = {}              # scripts written since the start, by what they say: shown, then approved
        self.product_names = ProductNames(self)          # the packet names the farmer hears
        self.demo_mode = None                           # the local demo's Real / Simulated switch (run_demo.py); none live
        self.sheet = GoogleSheet(e, opener=self._open)   # the agronomist's live Google Sheet, when connected
        self.visit_wait = None                          # () -> timedelta: Connect's wait before a visit call, for the page
        self._weather_cache: dict[str, tuple[datetime, dict]] = {}
        with self.lock:
            conn = self._db()
            fd.ensure_schema(conn)
            conn.executescript(_MOCK_SCHEMA)
            conn.commit()
            # the demo farmers are added once: once cleared they stay cleared (user, 17 Dec 2026)
            if not self._one("SELECT v FROM mock_settings WHERE k='demo_seeded'"):
                for fid in self.demo:
                    if not self._one("SELECT farmer_id FROM farmers WHERE farmer_id=?", (fid,)):
                        self._seed(self.demo[fid])
                self._exec("INSERT INTO mock_settings(k, v) VALUES('demo_seeded', '1')")
            # the FPO that was always on the list: put there once, so it can be deleted (user, 19 Dec 2026)
            if not self._one("SELECT v FROM mock_settings WHERE k='fpos_seeded'"):
                self._exec("INSERT OR IGNORE INTO mock_fpos(name, added_at) VALUES('Basavaraj K', '')")
                self._exec("INSERT INTO mock_settings(k, v) VALUES('fpos_seeded', '1')")
            # the demo farmers (demo_data.json) are simulated test farmers and never get a phone; a farmer added in the
            # form is a real farmer (4 Dec 2026): real calls, any valid mobile number, only with consent
            for r in self._rows("SELECT farmer_id, is_demo, phone FROM farmers"):
                if r["farmer_id"] in self.demo and (r["phone"] or "") != "":
                    self._upsert("farmers", {"farmer_id": r["farmer_id"], "phone": ""})
                elif r["farmer_id"] not in self.demo and r["is_demo"]:
                    self._upsert("farmers", {"farmer_id": r["farmer_id"], "is_demo": 0})
            self._import_state(Path(state_path))
            self.bills = FpoBillStore(conn, self.lock, self._now, self.record_outcome, env=e, ocr_fn=ocr_fn, opener=self._open)
        if self.background and reminder_interval_s > 0:
            threading.Thread(
                target=self._reminder_loop,
                args=(float(reminder_interval_s),),
                daemon=True,
                name="ack121-reminder-worker",
            ).start()

    def _reminder_loop(self, interval_s: float) -> None:
        while not self._stop_event.wait(interval_s):
            try:
                self.bills.check_six_hour_reminders()
                self.bills.check_delivery_followups(get_farmer_fn=self._record)
            except Exception:
                pass

    def close(self) -> None:
        self._stop_event.set()
        if self._sqlite is not None:
            try:
                self._sqlite.close()
            except Exception:
                pass
            self._sqlite = None

    # -- database --------------------------------------------------------------------------------------------------------
    def _db(self):
        if db.is_postgres(self.target):
            if self._pg is None:                            # one connection for all requests: the web server answers each
                self._pg = db.own_connection(self.target)   # in its own thread, and one per thread would exhaust Supabase
            return self._pg
        if self._sqlite is None:
            self._sqlite = db.connect(self.target, check_same_thread=False)
        return self._sqlite

    def _rows(self, sql: str, params=()) -> list[dict]:
        with self.lock:
            cur = self._db().execute(sql, params)
            names = [d[0] for d in cur.description]
            return [dict(zip(names, r)) for r in cur.fetchall()]

    def _one(self, sql: str, params=()) -> dict | None:
        rows = self._rows(sql, params)
        return rows[0] if rows else None

    def _exec(self, sql: str, params=()) -> None:
        with self.lock:
            conn = self._db()
            conn.execute(sql, params)
            conn.commit()

    def _upsert(self, table: str, row: dict) -> None:
        with self.lock:
            fd.upsert(self._db(), table, row)

    def _stamp(self) -> str:
        return self._now().isoformat(timespec="seconds")

    # -- seed and one-time import ----------------------------------------------------------------------------------------
    def _seed(self, f: dict, farmer_id: str | None = None, name: str | None = None, place: dict | None = None,
              ids: tuple[str, str, str] | None = None, phone: str = "", language: str | None = None,
              consent: bool | None = None, advisory_status: str | None = None, gps: tuple | None = None,
              is_demo: bool = True) -> None:
        """Writes one farmer's records (shaped like demo_data.json) into the farmer tables, marked as demo."""
        fid = farmer_id or f["farmer_id"]
        loc, farm, cyc, team = {**f["location"], **(place or {})}, f["farm"], f["crop_cycle"], f["team"]
        plot_id, cycle_id, rx_id = ids or (farm["plot_id"], cyc["cycle_id"], (f.get("prescription") or {}).get("prescription_id"))
        lat, lon = gps or (farm["lat"], farm["lon"])
        st = f.get("seed_treatment") or {}
        seed = (st.get("details") or "") + (f" Treated on {st['treated_on']}." if st.get("treated_on") else "") if st.get("done") else ""
        irr = f.get("irrigation") or {}
        station = (f.get("weather_setup") or {}).get("weather_station")
        self._upsert("farmers", {
            "farmer_id": fid, "name": name or f["name"], "phone": phone, "language": language or f["language"],
            "consent": int(f["consent"] if consent is None else consent), "active": int(f.get("active", True)), "is_demo": int(is_demo),
            "state": loc.get("state"), "district": loc.get("district"), "taluk": loc.get("taluk"), "village": loc.get("village"),
            "agronomist": team.get("agronomist"), "fpo_operator": team.get("fpo_operator"), "source": "connect",
            "source_id": None if farmer_id else f["farmer_id"]})          # an added farmer is not a copy of a demo one
        lr = f.get("land_record") or {}
        self._upsert("farms", {
            "farm_id": plot_id, "farmer_id": fid, "survey_no": loc.get("survey_no"), "hissa_no": lr.get("hissa_no"),
            "recorded_area_acres": lr.get("recorded_area_acres"), "area_acres": farm.get("area_acres"),
            "cultivated_acres": farm.get("cultivated_acres"), "land_type": farm.get("land_type"), "soil_type": farm.get("soil_type"),
            "irrigation_source": irr.get("source"), "irrigation_method": irr.get("method"), "lat": lat, "lon": lon,
            "weather_station_id": (station or {}).get("name") if isinstance(station, dict) else station, "source": "connect"})
        self._upsert("crop_cycles", {
            "cycle_id": cycle_id, "farm_id": plot_id, "farmer_id": fid, "season": cyc.get("season"), "crop": cyc.get("crop"),
            "variety": cyc.get("variety"), "establishment_method": cyc.get("establishment_method"),
            "planned_planting_date": cyc.get("planned_planting_date"), "actual_planting_date": cyc.get("actual_planting_date"),
            "stage": cyc.get("stage"), "seed_treatment": seed, "status": "active", "source": "connect"})
        for i in f.get("basal_inputs") or []:
            self._upsert("crop_inputs", {"cycle_id": cycle_id, "kind": "basal", "product": i.get("input"),
                                         "quantity": i.get("quantity"), "unit": i.get("unit"), "applied_on": i.get("applied_on")})
        for s in f.get("sprays") or []:
            self._upsert("crop_inputs", {"cycle_id": cycle_id, "kind": "spray", "product": s.get("product"),
                                         "target": s.get("target"), "applied_on": s.get("date"), "note": s.get("note")})
        if irr.get("notes"):
            self._upsert("crop_inputs", {"cycle_id": cycle_id, "kind": "irrigation", "note": irr["notes"]})
        rx = f.get("prescription")
        if rx and rx_id:
            status = advisory_status or rx.get("status", "draft")
            self._upsert("advisories", {
                "advisory_id": rx_id, "farmer_id": fid, "cycle_id": cycle_id, "visit_id": "",
                "items": json.dumps(rx.get("items") or [], ensure_ascii=False), "notes": rx.get("notes") or "",
                "status": status, "version": 1, "approved_by": rx.get("approved_by") if status == "approved" else "",
                "approved_on": rx.get("approved_on") if status == "approved" else "", "source": "connect"})

    def _import_state(self, path: Path) -> None:
        """The pre-ACK-105 state.json: team phones, visits, events and outcomes move into the tables, then it is renamed."""
        if not path.is_file():
            return
        try:
            s = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            return
        for fid, phone in (s.get("phones") or {}).items():
            try:
                digits = clean_phone(phone)
            except ValueError:
                continue
            if fid not in self.demo and self._one("SELECT farmer_id FROM farmers WHERE farmer_id=?", (fid,)):
                self._upsert("farmers", {"farmer_id": fid, "phone": digits})
        for v in s.get("visits") or []:
            if v.get("visit_id") and not self._one("SELECT visit_id FROM visits WHERE visit_id=?", (v["visit_id"],)):
                self._upsert("visits", {"visit_id": v["visit_id"], "farmer_id": v.get("farmer_id"), "cycle_id": v.get("cycle_id"),
                                        "visited_by": v.get("agronomist"), "observation": v.get("observations"),
                                        "visited_on": str(v.get("completed_at") or "")[:10], "status": "done",
                                        "done_at": v.get("completed_at")})
        for table, key in (("mock_trust_ai_events", "events"), ("mock_trust_ai_outcomes", "outcomes")):
            for item in s.get(key) or []:
                if item.get("event_id"):
                    self._exec(f"INSERT OR IGNORE INTO {table}(event_id, farmer_id, at, data) VALUES(?,?,?,?)",
                               (item["event_id"], item.get("farmer_id"), item.get("occurred_at") or item.get("received_at") or "",
                                json.dumps(item, ensure_ascii=False)))
        path.replace(path.with_name(path.name + ".imported"))

    # -- reading one farmer as Trust AI would show them --------------------------------------------------------------------
    def _record(self, fid: str) -> dict | None:
        """The farmer's records from the tables, in the shape the dashboard and the context use."""
        fr = self._one("SELECT * FROM farmers WHERE farmer_id=?", (fid,))
        if not fr:
            return None
        farm = self._one("SELECT * FROM farms WHERE farmer_id=? ORDER BY created_at, farm_id", (fid,)) or {}
        cyc = self._one("SELECT * FROM crop_cycles WHERE farmer_id=? AND status='active' ORDER BY updated_at DESC", (fid,)) or {}
        inputs = self._rows("SELECT * FROM crop_inputs WHERE cycle_id=? ORDER BY applied_on, input_id", (cyc.get("cycle_id"),))
        rx = self._one("SELECT * FROM advisories WHERE farmer_id=? AND cycle_id=? ORDER BY updated_at DESC",
                       (fid, cyc.get("cycle_id"))) if cyc else None
        meta = self._one("SELECT diagnosis, draft_observation FROM mock_advisory_meta WHERE farmer_id=?", (fid,)) or {}
        irr_note = next((i["note"] for i in inputs if i["kind"] == "irrigation"), "")
        seed = cyc.get("seed_treatment") or ""
        demo = self.demo.get(fr.get("source_id") or fid) or {}
        return {
            "farmer_id": fid, "name": fr["name"], "language": fr["language"] or "en", "consent": bool(fr["consent"]),
            "active": bool(fr["active"]), "is_demo": bool(fr["is_demo"]), "added": fid not in self.demo,
            "location": {"state": fr["state"] or "", "district": fr["district"] or "", "taluk": fr["taluk"] or "",
                         "village": fr["village"] or "", "survey_no": farm.get("survey_no") or ""},
            "land_record": {"owner_name": fr["name"], "survey_no": farm.get("survey_no") or "", "hissa_no": farm.get("hissa_no") or "",
                            "recorded_area_acres": farm.get("recorded_area_acres"), "source": "Land record (demo)"},
            "farm": {"plot_id": farm.get("farm_id") or "", "area_acres": farm.get("area_acres"),
                     "cultivated_acres": farm.get("cultivated_acres"), "land_type": farm.get("land_type") or "",
                     "soil_type": farm.get("soil_type") or "", "lat": farm.get("lat"), "lon": farm.get("lon")},
            "weather_setup": {"source": "Open-Meteo", "model": "best_match",
                              "weather_station": {"name": farm["weather_station_id"]} if farm.get("weather_station_id") else None},
            "crop_cycle": {k: cyc.get(k) or "" for k in ("cycle_id", "season", "crop", "variety", "establishment_method",
                                                          "planned_planting_date", "actual_planting_date", "stage")},
            "basal_inputs": [{"input": i["product"], "quantity": i["quantity"], "unit": i["unit"] or "", "applied_on": i["applied_on"] or ""}
                             for i in inputs if i["kind"] == "basal"],
            "seed_treatment": {"done": bool(seed), "details": seed, "treated_on": ""},
            "sprays": [{"date": i["applied_on"] or "", "target": i["target"] or "", "product": i["product"] or "", "note": i["note"] or ""}
                       for i in inputs if i["kind"] == "spray"],
            "irrigation": {"source": farm.get("irrigation_source") or "", "method": farm.get("irrigation_method") or "", "notes": irr_note or ""},
            "team": {"agronomist": fr["agronomist"] or "", "fpo_operator": fr["fpo_operator"] or "",
                     "fpo_email": self.fpo_email(fr["fpo_operator"] or "")},
            "scenario": demo.get("scenario"),
            "call_scenario": demo.get("call_scenario", "") if fr["is_demo"] else "",
            "draft_observation": meta.get("draft_observation") or "",
            "draft_diagnosis": meta.get("diagnosis") or "",
            "prescription": None if not rx else {
                "prescription_id": rx["advisory_id"], "items": json.loads(rx["items"] or "[]"), "notes": rx["notes"] or "",
                "kind": "custom" if (rx.get("kind") or "") == "custom" else "product",
                # said to the farmer on the day of the call: 'today' may be wrong by then (a warning before approving)
                "day_words": day_words(f"{rx['notes'] or ''}\n{rx.get('spoken') or ''}") if (rx.get("kind") or "") == "custom" else [],
                "spoken": rx.get("spoken") or "", "one_way": bool(rx.get("one_way")), "follow_up": bool(rx.get("follow_up")),
                "recommendation": bool(rx.get("recommendation")),
                "diagnosis": meta.get("diagnosis") or "",
                "status": rx["status"], "version": rx["version"], "approved_by": rx["approved_by"] or "",
                "approved_on": rx["approved_on"] or ""},
            "_phone": fr["phone"] or "",
        }

    def _phone_for_call(self, rec: dict) -> str:
        """Only a real farmer's phone is given out: demo farmers are simulated and never really called."""
        return "" if rec["is_demo"] else rec["_phone"]

    @property
    def farmers(self) -> list[str]:
        return [r["farmer_id"] for r in self._rows("SELECT farmer_id FROM farmers ORDER BY farmer_id")]

    def _visits(self, fid: str) -> list[dict]:
        return [{"visit_id": v["visit_id"], "farmer_id": v["farmer_id"], "cycle_id": v["cycle_id"], "agronomist": v["visited_by"] or "",
                 "observations": v["observation"] or "", "completed_at": v["done_at"] or ""}
                for v in self._rows("SELECT * FROM visits WHERE farmer_id=? AND status='done' ORDER BY done_at", (fid,))]

    def _logged(self, table: str, fid: str | None = None, event_id: str | None = None) -> list[dict]:
        where, params = ("farmer_id=?", (fid,)) if fid else ("event_id=?", (event_id,))
        return [json.loads(r["data"]) for r in self._rows(f"SELECT data FROM {table} WHERE {where} ORDER BY at, event_id", params)]

    def _log_event(self, ev: dict) -> None:
        self._exec("INSERT OR REPLACE INTO mock_trust_ai_events(event_id, farmer_id, at, data) VALUES(?,?,?,?)",
                   (ev["event_id"], ev["farmer_id"], ev.get("occurred_at") or "", json.dumps(ev, ensure_ascii=False)))

    # -- add, edit, remove -------------------------------------------------------------------------------------------------
    @staticmethod
    def _mobile(phone: str) -> str:
        """A real farmer's number: an Indian mobile, 10 digits starting 6 to 9 (empty is allowed: then no call)."""
        digits = clean_phone(phone)
        if digits and digits[0] not in "6789":
            raise ValueError("phone number must be an Indian mobile (10 digits starting with 6, 7, 8 or 9)")
        return digits

    def _used_ids(self) -> set:
        """Every farmer id ever used here, also by a removed farmer: the calls and cases Agrythm Connect keeps must never
        show up under somebody new (field test, 18 Dec 2026: cases of 7 and 13 Dec under farmers added that morning)."""
        used = set(self.farmers)
        for table in ("visits", "mock_trust_ai_events", "visit_calls", "call_cases"):
            if db.table_columns(self._db(), table):
                used |= {r["farmer_id"] for r in self._rows(f"SELECT DISTINCT farmer_id FROM {table}")}
        return used

    def _own_cases(self, fid: str, cases: list, created_at: str | None = None) -> list:
        """Agrythm Connect's cases of this farmer, without those from before they were added: the id was somebody else's."""
        if not cases:
            return []
        if created_at is None:
            created_at = (self._one("SELECT created_at FROM farmers WHERE farmer_id=?", (fid,)) or {}).get("created_at")
        added = str(created_at or "")[:10]
        return [c for c in cases if not added or str(c.get("created_at") or c.get("call_date") or added)[:10] >= added]

    def add_farmer(self, name: str, village: str, district: str = "", phone: str = "", language: str = "kn",
                   consent: bool = True, fpo_available: bool = True, fpo_operator: str = "", agronomist: str | None = None) -> dict:
        """A farmer typed in the form. Their farm, crop and advisory start as a copy of the first demo farmer's; the advisory
        starts as a draft, so it must be approved before it is ever read out."""
        name, village, district = (str(x or "").strip()[:60] for x in (name, village, district))
        if not name or not village:
            raise ValueError("name and village are required")
        if re.search(r"\d", name):
            raise ValueError("a name must not contain digits")
        if language not in LANGUAGES:
            raise ValueError("language must be one of kn, hi, te, en")
        digits = self._mobile(phone)
        with self.lock:                     # never reuse an id: a removed farmer's history must not carry over
            used = self._used_ids()
            n = len(self.demo) + 1
            while f"TA-F{n:03d}" in used:
                n += 1
            fid = f"TA-F{n:03d}"
            base = next(iter(self.demo.values()))
            gps = self._geocode(village, district)
            self._seed(base, farmer_id=fid, name=name, ids=(f"TA-P{n:03d}", f"TA-C{n:03d}", f"RX-{n:03d}"), phone=digits,
                       language=language, consent=consent, advisory_status="draft", is_demo=False,
                       place={"village": village, "district": district or base["location"]["district"], "taluk": ""}, gps=gps)
            if agronomist is not None:                  # else the copied demo farmer's, as before
                self._upsert("farmers", {"farmer_id": fid, "agronomist": self._known_agronomist(agronomist) or agronomist.strip()[:60]})
            if not fpo_available:
                self._upsert("farmers", {"farmer_id": fid, "fpo_operator": ""})
            elif str(fpo_operator or "").strip():
                self._upsert("farmers", {"farmer_id": fid, "fpo_operator": str(fpo_operator).strip()[:60]})
        return {"farmer_id": fid, "name": name}

    def _district_of(self, village: str) -> tuple[str, str] | None:
        """(district, state) of a village, from India Post's directory. ('', '') when it is in more than one district (never
        a guess), None when it is not known there. 'Hokrana B' is also looked up as 'Hokrana'."""
        name = " ".join(str(village or "").split())
        if name.lower() in KNOWN_PLACES:
            return KNOWN_PLACES[name.lower()]
        for asked in dict.fromkeys((name, re.sub(r"\s*\(?\b[A-Za-z]\)?$", "", name))):
            if len(asked) < 3:
                continue
            try:
                req = urllib.request.Request(POST_OFFICES + urllib.parse.quote(asked), headers={"User-Agent": "Mozilla/5.0"})
                with self._open(req, timeout=10) as r:
                    data = json.load(r)
                offices = (data[0].get("PostOffice") or []) if isinstance(data, list) and data else []
            except Exception:
                return None                             # the directory is down: the import goes on without it
            places = {(str(o.get("District") or "").strip(), str(o.get("State") or "").strip()) for o in offices} - {("", "")}
            if places:
                return next(iter(places)) if len(places) == 1 else ("", "")
        return None

    def fill_districts(self, plots: list[dict]) -> list[dict]:
        """The sheet has villages only: each plot's district and state are looked up from the village (user, 18 Dec 2026).
        What the sheet says always wins; one that is not certain stays empty and the preview says so."""
        seen: dict[str, tuple | None] = {}
        for p in plots:
            if p.get("district") or not p.get("village"):
                continue
            key = p["village"].lower()
            if key not in seen:
                seen[key] = self._district_of(p["village"])
            found = seen[key]
            if found and found[0]:
                p["district"], p["state"] = found[0], p.get("state") or found[1]
            else:
                p.setdefault("problems", []).append("this village name is in more than one district: set it in Edit farmer"
                                                    if found else "district not found: set it in Edit farmer")
        return plots

    def import_plots(self, plots: list[dict], agronomist: str = "", fpo_operator: str = "") -> dict:
        """The plots read from the agronomist's workbook (sheet_import.read_workbook): one record each, real farmers. A plot
        imported before is updated, wherever its row is now, and its advisory, visits and calls stay."""
        from sheet_import import row_key
        if any("known_id" not in p for p in plots):
            plots = self.find_imported(plots)
        added = updated = 0
        ids = []
        with self.lock:
            used = self._used_ids()
            for p in plots:
                key = row_key(p)
                old = self._one("SELECT farmer_id FROM farmers WHERE farmer_id=?", (p["known_id"],)) if p["known_id"] else None
                if old:
                    fid = old["farmer_id"]
                    farm = self._one("SELECT farm_id FROM farms WHERE farmer_id=? ORDER BY created_at, farm_id", (fid,)) or {}
                    cyc = self._one("SELECT cycle_id FROM crop_cycles WHERE farmer_id=? AND status='active'", (fid,)) or {}
                    n = int(re.sub(r"\D", "", fid) or 0)
                    pid, cid = farm.get("farm_id") or f"TA-P{n:03d}", cyc.get("cycle_id") or f"TA-C{n:03d}"
                    self._exec("DELETE FROM crop_inputs WHERE cycle_id=?", (cid,))
                    updated += 1
                else:
                    n = len(self.demo) + 1
                    while f"TA-F{n:03d}" in used:
                        n += 1
                    fid, pid, cid = f"TA-F{n:03d}", f"TA-P{n:03d}", f"TA-C{n:03d}"
                    used.add(fid)
                    added += 1
                was = self._one("SELECT name, language, village, district, state, phone, active, agronomist, fpo_operator FROM farmers WHERE farmer_id=?", (fid,)) or {} if old else {}
                p = {**p, "name": p["name"] or was.get("name") or "", "village": p["village"] or was.get("village") or ""}
                no_language = "language" in (p.get("missing") or ()) and (not old or self._language_missing(fid))
                if "language" in (p.get("missing") or ()) and not no_language:
                    p["language"] = was.get("language") or p["language"]    # set by hand: the empty cell does not undo it
                district = p.get("district") or was.get("district") or ""       # one set by hand is never emptied
                state = p.get("state") or was.get("state") or ""
                planted = p.get("planted") or ""
                f = {"farmer_id": fid, "name": p["name"][:60], "language": p["language"], "consent": True,
                     "active": bool(was.get("active", 1)),      # one whose calls were stopped stays stopped
                     "location": {"state": state, "district": district, "taluk": "", "village": p["village"][:60], "survey_no": p["survey"]},
                     "land_record": {"source": "Agronomist's workbook", "owner_name": p["name"][:60], "survey_no": p["survey"],
                                     "hissa_no": p["hissa"], "recorded_area_acres": p["acres"]},
                     "farm": {"plot_id": pid, "area_acres": p["acres"], "cultivated_acres": p["acres"], "land_type": "",
                              "soil_type": p.get("soil") or "", "lat": None, "lon": None},
                     "crop_cycle": {"cycle_id": cid, "season": "", "crop": p.get("crop") or "Watermelon", "variety": p.get("variety") or "",
                                    "establishment_method": f"Spacing {p['spacing']}" if p.get("spacing") else "",
                                    "planned_planting_date": planted, "actual_planting_date": planted, "stage": ""},
                     "basal_inputs": [], "seed_treatment": {"done": False},
                     "sprays": [{"date": st["date"], "target": "", "product": st["what"], "note": ""} for st in p.get("steps") or []],
                     "irrigation": {"source": "", "method": "Drip" if any("drip" in st["what"].lower() for st in p.get("steps") or []) else "",
                                    "notes": ""},
                     # who looks after a farmer is chosen for new ones: importing again never undoes a change made here
                     "team": {"agronomist": was.get("agronomist") or agronomist or "",
                              "fpo_operator": (was.get("fpo_operator") or "") if old else fpo_operator or ""}}
                if not old:                                      # a new plot starts with an empty draft advisory
                    f["prescription"] = {"items": [], "notes": "", "status": "draft"}
                rx_id = None if old else "RX-" + fid.split("-")[-1][1:]
                self._seed(f, farmer_id=fid, ids=(pid, cid, rx_id),
                           phone=p["phone"] or was.get("phone") or "", is_demo=False, gps=(self._geocode(p["village"], district) if p["village"] else None)
                           or (self._geocode(district, district) if district else None) or (None, None))
                self._upsert("farmers", {"farmer_id": fid, "source_id": key})
                self._flag_language(fid, no_language)
                ids.append(fid)
        self._weather_cache.clear()
        return {"added": added, "updated": updated, "farmer_ids": ids}

    def find_imported(self, rows: list[dict], guess: bool = True) -> list[dict]:
        """Every row of the sheet with known_id: the farmer imported from it before, or ""."""
        from sheet_import import match_rows
        records = []
        for f in self._rows("SELECT farmer_id, source_id, name, village, phone FROM farmers WHERE source_id LIKE 'xl:%' ORDER BY farmer_id"):
            farm = self._one("SELECT survey_no, hissa_no FROM farms WHERE farmer_id=? ORDER BY created_at, farm_id", (f["farmer_id"],)) or {}
            cyc = self._one("SELECT actual_planting_date FROM crop_cycles WHERE farmer_id=? AND status='active' ORDER BY updated_at DESC",
                            (f["farmer_id"],)) or {}
            records.append({**f, "plot": "/".join(str(x) for x in (farm.get("survey_no"), farm.get("hissa_no")) if x),
                            "planted": cyc.get("actual_planting_date") or ""})
        return [{**p, "known_id": fid} for p, fid in zip(rows, match_rows(rows, records, guess))]

    # what every farmer must have (user, 19 Dec 2026). An empty name, phone or village is seen in the record; a call needs some
    # language, so Kannada is kept there and that nobody chose it is remembered here
    def _flag_language(self, fid: str, missing: bool) -> None:
        self._exec("DELETE FROM mock_settings WHERE k=?", (f"no_language:{fid}",))
        if missing:
            self._exec("INSERT INTO mock_settings(k, v) VALUES(?, '1')", (f"no_language:{fid}",))

    def _language_missing(self, fid: str) -> bool:
        return bool(self._one("SELECT v FROM mock_settings WHERE k=?", (f"no_language:{fid}",)))

    @staticmethod
    def _missing(fr: dict, no_language: bool) -> list[str]:
        if fr.get("is_demo"):
            return []                                           # test farmers have no phone number on purpose
        gone = {"name": not fr.get("name"), "phone": not fr.get("phone"), "language": no_language, "village": not fr.get("village")}
        return [k for k, v in gone.items() if v]

    def update_farmer(self, fid: str, values: dict) -> dict:
        rec = self._record(fid)
        if not rec:
            raise KeyError(fid)
        by_table: dict[str, dict] = {}
        values = dict(values or {})
        if not values.get("farmers.language", "-") and self._language_missing(fid):
            values.pop("farmers.language")                      # still "Not set" in the form: the flag stays
        for path, value in values.items():
            if path not in _EDIT:
                raise ValueError(f"{path} cannot be edited here")
            table, col = path.split(".")
            by_table.setdefault(table, {})[col] = clean_value(_EDIT[path], value)
        keys = {"farmers": ("farmer_id", fid), "farms": ("farm_id", rec["farm"]["plot_id"]),
                "crop_cycles": ("cycle_id", rec["crop_cycle"]["cycle_id"])}
        for table, row in by_table.items():
            key, key_value = keys[table]
            if not key_value:
                raise ValueError(f"this farmer has no {table[:-1].replace('_', ' ')} to edit")
            self._upsert(table, {key: key_value, **row})
        if "farmers.language" in values:
            self._flag_language(fid, False)
        if "farmers.fpo_operator" in (values or {}):
            new_fpo = str((by_table.get("farmers") or {}).get("fpo_operator") or "").strip()
            updated = self._record(fid)
            if new_fpo and (updated.get("prescription") or {}).get("status") == "approved":
                self.bills.notify_fpo_advisory_approved(farmer=updated, advisory=updated.get("prescription"))
            else:
                self.bills.clear_fpo_notifications(fid)
        self._weather_cache.pop(fid, None)
        return {"farmer_id": fid, "saved": sorted(values or {})}

    def remove_farmer(self, fid: str) -> dict:
        """Deletes a farmer's record, demo farmers too (user, 18 Dec 2026). Their visits and calls stay in the history, and
        their calls still waiting in Agrythm Connect are cancelled, so nobody deleted is rung."""
        if not self._record(fid):
            raise KeyError(fid)
        if self.connect_base:
            try:
                self._connect_req("POST", f"/api/farmers/{urllib.parse.quote(fid)}/cancel-waiting", {}, actor_id="trust_ai_admin")
            except ConnectApiError:
                pass                                         # Connect is away: without the record there is no number to ring
        cycles = [r["cycle_id"] for r in self._rows("SELECT cycle_id FROM crop_cycles WHERE farmer_id=?", (fid,))]
        with self.lock:
            for c in cycles:
                self._exec("DELETE FROM crop_inputs WHERE cycle_id=?", (c,))
            for table in ("advisories", "crop_cycles", "farms", "farmers"):
                self._exec(f"DELETE FROM {table} WHERE farmer_id=?", (fid,))
            self._flag_language(fid, False)
        return {"removed": fid}

    def remove_farmers(self, fids: list) -> dict:
        """Several at once, from the admin's list. One that is gone already is left out, never an error."""
        removed = []
        for fid in dict.fromkeys(str(f or "").strip() for f in fids):
            try:
                removed.append(self.remove_farmer(fid)["removed"])
            except KeyError:
                pass
        return {"removed": removed, "count": len(removed)}

    def delete_call_logs(self, event_ids: list, actor: str = "") -> dict:
        """Deletes call logs in Agrythm Connect and their results kept here."""
        out = self._connect_req("POST", "/api/calls/delete", {"call_ids": [str(e) for e in event_ids]},
                                actor_id=actor or "trust_ai_admin")
        self._forget_calls(self._deleted_calls())
        return out

    def _deleted_calls(self) -> list[str]:
        """The calls whose log was deleted, here or in Agrythm Connect. [] when it cannot be asked."""
        try:
            ids = self._connect_req("GET", "/api/calls/deleted").get("call_ids")
            return [str(i) for i in ids] if isinstance(ids, list) else []
        except (ConnectApiError, AttributeError):
            return []

    def _forget_calls(self, ids: list[str]) -> None:
        for eid in ids:
            self._exec("DELETE FROM mock_trust_ai_outcomes WHERE event_id=?", (eid,))

    def set_phone(self, fid: str, phone: str) -> dict:
        if not self._record(fid):
            raise KeyError(fid)
        if fid in self.demo:
            raise ValueError("demo farmers are only simulated and never get a phone: add a real farmer instead")
        digits = self._mobile(phone)
        self._upsert("farmers", {"farmer_id": fid, "phone": digits})
        return {"farmer_id": fid, "phone": digits}

    def _geocode(self, village: str, district: str) -> tuple[float, float] | None:
        from weathercall.adapters.open_meteo import name_variants
        village = name_variants(village)[-1]                  # the spelling the map knows: Zaheerabad is Zahirabad there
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

    # -- what the dashboard reads ------------------------------------------------------------------------------------------
    def _days_after_planting(self, rec: dict) -> int | None:
        try:
            planted = datetime.fromisoformat(rec["crop_cycle"]["actual_planting_date"]).date()
        except (KeyError, ValueError, TypeError):
            return None
        return (self._now().date() - planted).days

    def role_options(self) -> dict:
        return {
            "roles": ["admin", "agronomist", "fpo"],
            "agronomists": [a["name"] for a in self.agronomists()],
            "fpo_operators": [f["name"] for f in self.fpos()],
        }

    # -- the agronomists (user, 19 Dec 2026): added and deleted by the admin. Whoever looks after a farmer is always one --------
    def agronomists(self) -> list[dict]:
        """[{name, farmers}], by name: the ones added, and everyone on a farmer's record."""
        return self._people("mock_agronomists", "agronomist")

    def _people(self, table: str, column: str) -> list[dict]:
        count: dict[str, int] = {}
        for r in self._rows(f"SELECT {column} AS who FROM farmers"):
            name = str(r.get("who") or "").strip()
            if name:
                count[name] = count.get(name, 0) + 1
        names = {r["name"] for r in self._rows(f"SELECT name FROM {table}")} | set(count)
        return [{"name": n, "farmers": count.get(n, 0)} for n in sorted(names, key=str.lower)]

    @staticmethod
    def _as_kept(name: str, people: list[dict]) -> str:
        """The name as it is kept ('chetan dabke' finds 'Chetan Dabke'), or ''."""
        want = " ".join(str(name or "").split()).lower()
        return next((a["name"] for a in people if a["name"].lower() == want), "") if want else ""

    def _known_agronomist(self, name: str) -> str:
        return self._as_kept(name, self.agronomists())

    def _keep_agronomist(self, *names: str) -> None:
        for n in names:
            if n:
                self._exec("INSERT OR IGNORE INTO mock_agronomists(name, added_at) VALUES(?,?)", (n, self._now().isoformat(timespec="seconds")))

    @staticmethod
    def _admin_only(role: str) -> None:
        if str(role or "").strip().lower() not in ("", "admin"):
            raise PermissionError("Only Admin can add, delete or change agronomists and FPOs")

    def add_agronomist(self, name: str, *, role: str = "") -> dict:
        self._admin_only(role)
        name = " ".join(str(name or "").split())
        if not name:
            raise ValueError("type the agronomist's name")
        if len(name) > 60 or re.search(r"[\d<>@]", name):
            raise ValueError("a name has no digits or signs, and at most 60 letters")
        with self.lock:
            if self._known_agronomist(name):
                raise ValueError(f"{self._known_agronomist(name)} is already on the list")
            self._keep_agronomist(name)
        return {"added": name, "agronomists": self.agronomists()}

    def delete_agronomist(self, name: str, move_to: str = "", *, role: str = "", actor: str = "") -> dict:
        """Takes an agronomist off the list. Their farmers must go to another one first: a farmer is never left with nobody.
        Visits and advisories they did keep their name."""
        self._admin_only(role)
        kept = self._known_agronomist(name)
        if not kept:
            raise KeyError(name)
        theirs = [r["farmer_id"] for r in self._rows("SELECT farmer_id, agronomist FROM farmers") if (r["agronomist"] or "").strip() == kept]
        if theirs:
            target = self._known_agronomist(move_to)
            if not target or target == kept:
                raise ValueError(f"{kept} looks after {len(theirs)} farmer{'' if len(theirs) == 1 else 's'}: choose another agronomist for them first")
            self.reassign_farmers(theirs, target, f"{kept} was deleted", role="admin", actor=actor)
        self._exec("DELETE FROM mock_agronomists WHERE name=?", (kept,))
        return {"deleted": kept, "moved": len(theirs), "agronomists": self.agronomists()}

    # -- the FPOs (user, 19 Dec 2026): the same, but a farmer may have none: then nobody waits for an FPO's bill ------------------
    def fpos(self) -> list[dict]:
        """[{name, farmers, email}], by name. The email gets the bill reminders."""
        emails = {r["operator"]: r["email"] or "" for r in self._rows("SELECT operator, email FROM mock_fpo_contacts")}
        return [{**f, "email": emails.get(f["name"], "")} for f in self._people("mock_fpos", "fpo_operator")]

    def add_fpo(self, name: str, email: str = "", *, role: str = "") -> dict:
        self._admin_only(role)
        name = " ".join(str(name or "").split())
        if not name:
            raise ValueError("type the FPO's name")
        if len(name) > 60 or re.search(r"[<>@]|\d{6}", name):
            raise ValueError("the FPO's name has at most 60 letters, and no email or phone number in it")
        with self.lock:
            if self._as_kept(name, self.fpos()):
                raise ValueError(f"{self._as_kept(name, self.fpos())} is already on the list")
            if str(email or "").strip():
                self.set_fpo_email(name, email)                 # checked first: a wrong address adds nobody
            self._exec("INSERT OR IGNORE INTO mock_fpos(name, added_at) VALUES(?,?)", (name, self._stamp()))
        return {"added": name, "fpos": self.fpos()}

    def delete_fpo(self, name: str, move_to: str = "", no_fpo: bool = False, *, role: str = "", actor: str = "") -> dict:
        """Takes an FPO off the list. Their farmers go to another one, or to none when the person says so."""
        self._admin_only(role)
        kept = self._as_kept(name, self.fpos())
        if not kept:
            raise KeyError(name)
        theirs = [r["farmer_id"] for r in self._rows("SELECT farmer_id, fpo_operator FROM farmers") if (r["fpo_operator"] or "").strip() == kept]
        if theirs:
            target = self._as_kept(move_to, self.fpos())
            if not no_fpo and (not target or target == kept):
                raise ValueError(f"{kept} serves {len(theirs)} farmer{'' if len(theirs) == 1 else 's'}: choose another FPO for them, or no FPO")
            self.set_fpo_for(theirs, "" if no_fpo else target, role="admin", actor=actor)
        self._exec("DELETE FROM mock_fpos WHERE name=?", (kept,))
        self._exec("DELETE FROM mock_fpo_contacts WHERE operator=?", (kept,))
        return {"deleted": kept, "moved": len(theirs), "fpos": self.fpos()}

    def set_fpo_for(self, fids: list, fpo: str, *, role: str = "", actor: str = "") -> dict:
        """Several farmers to one FPO of the list, or '' for none. One that is gone already is left out."""
        self._admin_only(role)
        target = self._as_kept(fpo, self.fpos()) if str(fpo or "").strip() else ""
        if str(fpo or "").strip() and not target:
            raise ValueError("choose an FPO from the list")
        done = []
        for fid in dict.fromkeys(str(f or "").strip() for f in fids):
            try:
                prev = str((self._one("SELECT fpo_operator FROM farmers WHERE farmer_id=?", (fid,)) or {}).get("fpo_operator") or "").strip()
                if prev:                                        # one whose last farmer moved away stays on the list
                    self._exec("INSERT OR IGNORE INTO mock_fpos(name, added_at) VALUES(?,?)", (prev, self._stamp()))
                self.set_farmer_fpo(fid, fpo_available=bool(target), fpo_operator=target, role="admin", actor=actor)
                self.bills.reassign_fpo(fid, target)
                done.append(fid)
            except KeyError:
                pass
        return {"moved": done, "count": len(done), "fpo": target}

    def reassign_farmers(self, fids: list, agronomist: str, reason: str = "", *, role: str = "", actor: str = "") -> dict:
        """Several farmers to one agronomist of the list. One that is gone already is left out."""
        self._admin_only(role)
        target = self._known_agronomist(agronomist)
        if not target:
            raise ValueError("choose an agronomist from the list")
        done = []
        for fid in dict.fromkeys(str(f or "").strip() for f in fids):
            try:
                self.reassign_farmer_agronomist(fid, target, reason, role="admin", actor=actor)
                done.append(fid)
            except KeyError:
                pass
        return {"moved": done, "count": len(done), "agronomist": target}

    def _authorize(self, fid: str, *, role: str = "", actor: str = "", write_kind: str = "", rec: dict | None = None) -> dict:
        rec = rec if rec is not None else self._record(fid)
        if not rec:
            raise KeyError(fid)
        self._check_role_access(
            fid,
            agro=str((rec.get("team") or {}).get("agronomist") or "").strip(),
            fpo=str((rec.get("team") or {}).get("fpo_operator") or "").strip(),
            rx_status=str(((rec.get("prescription") or {}).get("status")) or ""),
            role=role,
            actor=actor,
            write_kind=write_kind,
        )
        return rec

    def _authorize_light(self, fid: str, *, role: str = "", actor: str = "", write_kind: str = "") -> tuple[str, str]:
        """Fast 1-query role authorization returning (agronomist, fpo_operator) without loading full crop inputs/visits."""
        row = self._one("SELECT agronomist, fpo_operator FROM farmers WHERE farmer_id=?", (fid,))
        if not row:
            raise KeyError(fid)
        agro = str(row.get("agronomist") or "").strip()
        fpo = str(row.get("fpo_operator") or "").strip()
        rx_status = ""
        if str(role or "").strip().lower() == "fpo":
            cyc = self._one("SELECT cycle_id FROM crop_cycles WHERE farmer_id=? AND status='active' ORDER BY updated_at DESC", (fid,))
            if cyc:
                adv = self._one("SELECT status FROM advisories WHERE farmer_id=? AND cycle_id=? ORDER BY updated_at DESC", (fid, cyc["cycle_id"]))
                rx_status = str((adv or {}).get("status") or "")
        self._check_role_access(fid, agro=agro, fpo=fpo, rx_status=rx_status, role=role, actor=actor, write_kind=write_kind)
        return agro, fpo

    @staticmethod
    def _check_role_access(fid: str, *, agro: str, fpo: str, rx_status: str, role: str = "", actor: str = "", write_kind: str = "") -> None:
        r = str(role or "").strip().lower()
        a = str(actor or "").strip()
        if r == "agronomist":
            if not a or a != agro:
                raise PermissionError(f"Farmer {fid} is assigned to {agro or 'another agronomist'}, not {a or 'you'}")
            if write_kind in ("bill_submit", "reassign"):
                raise PermissionError(f"Agronomist cannot perform {write_kind}")
        elif r == "fpo":
            if not a or not fpo or a != fpo:
                raise PermissionError(f"Farmer {fid} is not served by FPO operator {a or 'unknown'}")
            if rx_status != "approved":
                raise PermissionError(f"Farmer {fid} does not have an approved advisory for FPO yet")
            if write_kind and write_kind != "bill_submit":
                raise PermissionError("FPO Panel can only view farmer approved advisories and submit FPO bills")
        elif r == "admin":
            if write_kind == "bill_approve":
                raise PermissionError("Bill approval belongs to the assigned agronomist, not Admin")
            if write_kind == "bill_submit":
                raise PermissionError("Switch to FPO Panel to upload or save FPO bills")
            # the admin writes visits and advisories too, so dictation and polish work there (user, 14 Dec 2026)

    def summaries(self, *, role: str = "", actor: str = "") -> list[dict]:
        r = str(role or "").strip().lower()
        a = str(actor or "").strip()
        with self.lock:
            farmer_rows = self._rows(
                "SELECT farmer_id, name, village, phone, is_demo, agronomist, fpo_operator FROM farmers ORDER BY farmer_id"
            )
            surveys: dict[str, str] = {}
            plots: dict[str, str] = {}
            for fr in self._rows("SELECT farmer_id, survey_no, hissa_no FROM farms ORDER BY created_at, farm_id"):
                surveys.setdefault(fr["farmer_id"], fr["survey_no"] or "")
                plots.setdefault(fr["farmer_id"], "/".join(str(x) for x in (fr["survey_no"], fr["hissa_no"]) if x))
            cycles: dict[str, dict] = {}
            for cy in self._rows("SELECT farmer_id, cycle_id, crop FROM crop_cycles WHERE status='active' ORDER BY updated_at"):
                cycles[cy["farmer_id"]] = cy
            rx_status: dict[tuple[str, str], str] = {}
            for ad in self._rows("SELECT farmer_id, cycle_id, status FROM advisories ORDER BY updated_at"):
                rx_status[(ad["farmer_id"], ad["cycle_id"])] = str(ad["status"] or "")
            no_language = {s["k"].split(":", 1)[1] for s in self._rows("SELECT k FROM mock_settings WHERE k LIKE 'no_language:%'")}
            last_visits: dict[str, str] = {}
            for vs in self._rows("SELECT farmer_id, MAX(done_at) AS last_visit FROM visits WHERE status='done' GROUP BY farmer_id"):
                last_visits[vs["farmer_id"]] = vs["last_visit"] or ""

        out = []
        for fr in farmer_rows:
            fid = fr["farmer_id"]
            agro = str(fr.get("agronomist") or "").strip()
            fpo = str(fr.get("fpo_operator") or "").strip()
            if r == "agronomist" and (not a or agro != a):
                continue
            cyc = cycles.get(fid) or {}
            cid = cyc.get("cycle_id") or ""
            if r == "fpo":
                st = rx_status.get((fid, cid), "")
                if not a or not fpo or fpo != a or st != "approved":
                    continue
            phone = "" if fr.get("is_demo") else (fr.get("phone") or "")
            out.append({
                "farmer_id": fid,
                "name": fr["name"],
                "village": fr.get("village") or "",
                "survey_no": surveys.get(fid, ""),
                "crop": cyc.get("crop") or "",
                "cycle_id": cid,
                "has_phone": bool(phone),
                "missing": self._missing(fr, fid in no_language),
                "added": fid not in self.demo,
                "last_visit": last_visits.get(fid, ""),
                "advisory": rx_status.get((fid, cid), ""),
                "plot": plots.get(fid, "") if fid not in self.demo else "",   # survey/hissa: tells a farmer's plots apart          # the list's status dot (redesign, 17 Dec 2026)
                "agronomist": agro,
                "fpo_operator": fpo,
            })
        return out

    def farmer(self, fid: str, *, role: str = "", actor: str = "") -> dict | None:
        rec = self._record(fid)
        if not rec:
            return None
        self._authorize(fid, role=role, actor=actor, rec=rec)
        flat = {
            "farmers": {
                "name": rec["name"], "language": rec["language"], "consent": rec["consent"], "active": rec["active"],
                **{k: rec["location"][k] for k in ("village", "taluk", "district", "state")}, **rec["team"],
            },
            "farms": {
                "survey_no": rec["location"]["survey_no"],
                "hissa_no": rec["land_record"]["hissa_no"],
                "recorded_area_acres": rec["land_record"]["recorded_area_acres"],
                "area_acres": rec["farm"]["area_acres"],
                "cultivated_acres": rec["farm"]["cultivated_acres"],
                "land_type": rec["farm"]["land_type"],
                "soil_type": rec["farm"]["soil_type"],
                "irrigation_source": rec["irrigation"]["source"],
                "irrigation_method": rec["irrigation"]["method"],
                "lat": rec["farm"]["lat"],
                "lon": rec["farm"]["lon"],
            },
            "crop_cycles": {**rec["crop_cycle"], "seed_treatment": rec["seed_treatment"]["details"]},
        }
        fields = []
        for path, label, kind in EDIT_FIELDS:
            table, col = path.split(".")
            v = flat[table].get(col)
            fields.append({"path": path, "label": label, "kind": kind, "value": "" if v is None else v})
        phone = self._phone_for_call(rec)
        rec.pop("_phone")
        return {**rec, "phone": phone, "days_after_planting": self._days_after_planting(rec),
                "edit_fields": fields,
                "missing": self._missing({**rec, "phone": phone, "village": rec["location"]["village"]}, self._language_missing(fid)),
                "visits": self._visits(fid)[::-1],
                "call_scenario": (self.demo.get(fid) or {}).get("call_scenario", "") if rec["is_demo"] else "",
                "events": self._logged("mock_trust_ai_events", fid)[::-1],
                "outcomes": self._logged("mock_trust_ai_outcomes", fid)[::-1],
                "bills": self.bills.list_bills(farmer_id=fid)}

    def weather(self, fid: str) -> dict:
        """Today and the next 2 days at the farm's GPS point, from the source the weather calls use, else Open-Meteo, else the last
        forecast that was read. Cached for 30 minutes."""
        row = self._one("SELECT lat, lon, weather_station_id FROM farms WHERE farmer_id=? ORDER BY created_at, farm_id", (fid,))
        if row is None:
            if not self._one("SELECT farmer_id FROM farmers WHERE farmer_id=?", (fid,)):
                raise KeyError(fid)
            return {"available": False, "error": "This farm has no GPS point"}
        lat, lon = row.get("lat"), row.get("lon")
        if lat is None or lon is None:
            return {"available": False, "error": "This farm has no GPS point"}
        cached = self._weather_cache.get(fid)
        if cached and self._now() - cached[0] < timedelta(minutes=30) and (cached[1].get("lat"), cached[1].get("lon")) == (lat, lon):
            return cached[1]
        station = {"name": row["weather_station_id"]} if row.get("weather_station_id") else None
        why = ""
        for source, ask in ((weatherapi.LABEL, self._weatherapi_days),) * bool(weatherapi.api_key()) + (("Open-Meteo", self._open_meteo_days),):
            try:
                days = ask(lat, lon)
            except Exception as exc:
                why = "The weather service is busy" if getattr(exc, "code", 0) == 429 else "The weather service did not answer"
                continue
            if days:
                out = {"available": True, "source": source, "fetched_at": self._stamp(), "lat": lat, "lon": lon, "days": days, "weather_station": station}
                self._weather_cache[fid] = (self._now(), out)
                self._exec("INSERT OR REPLACE INTO mock_settings(k, v) VALUES(?,?)", (f"weather:{fid}", json.dumps(out)))
                return out
            why = "The weather service has no forecast for this place"
        kept = self._one("SELECT v FROM mock_settings WHERE k=?", (f"weather:{fid}",))      # the last one, with its time (user, 26 Dec 2026)
        kept = json.loads(kept["v"]) if kept else {}
        days = [d for d in kept.get("days") or [] if d["date"] >= self._now().date().isoformat()]
        if days and (kept.get("lat"), kept.get("lon")) == (lat, lon):
            return {**kept, "days": days, "saved": True, "why": why}
        return {"available": False, "error": why}

    def _weatherapi_days(self, lat: float, lon: float) -> list[dict]:
        """The source of the weather calls: it does not refuse a shared hosting address, as Open-Meteo's free service does."""
        got = weatherapi.WeatherApiWeather(self._open).get_forecast("", lat, lon, self._now().date())
        return [{"date": d.isoformat(), "temp_min": r.temp_min_c, "temp_max": r.temp_max_c, "rain_chance": r.rain_chance_pct, "rain_mm": None,
                 "wind_max": r.wind_kmh, "humidity": r.humidity_pct} for d, r in sorted(got.items())][:3]

    def _open_meteo_days(self, lat: float, lon: float) -> list[dict]:
        q = urllib.parse.urlencode({
            "latitude": lat, "longitude": lon, "timezone": "Asia/Kolkata", "forecast_days": 3, "models": "best_match",
            "daily": "temperature_2m_min,temperature_2m_max,precipitation_probability_max,precipitation_sum,wind_speed_10m_max,relative_humidity_2m_mean"})
        with self._open(urllib.request.Request(f"{OPEN_METEO}?{q}", headers={"User-Agent": "mock-trust-ai/1.0"}), timeout=8) as r:
            d = json.load(r).get("daily", {})
        return [{"date": d["time"][i], "temp_min": d["temperature_2m_min"][i], "temp_max": d["temperature_2m_max"][i],
                 "rain_chance": d["precipitation_probability_max"][i], "rain_mm": d["precipitation_sum"][i],
                 "wind_max": d["wind_speed_10m_max"][i], "humidity": d.get("relative_humidity_2m_mean", [None] * 3)[i]}
                for i in range(len(d.get("time", [])))]

    # -- the triggers: visit done, advisory approved -----------------------------------------------------------------------
    # -- the agronomist's own visits, from the live Google Sheet (user, 19 Dec 2026): read and shown, never recorded by itself ------
    def _farmer_of_row(self, v: dict, farmers: list[dict]) -> list[dict]:
        """The plot's record: the one imported from this row, else the farmers with that name (and plot, when the sheet has one)."""
        if v["known_id"]:
            return [f for f in farmers if f["farmer_id"] == v["known_id"]]
        plain = lambda t: " ".join(str(t or "").lower().split())        # noqa: E731
        same = [f for f in farmers if plain(f["name"]) == plain(v["name"])]
        return [f for f in same if f["plot"] == v["plot"]] if v["plot"] else same

    @opens_once
    def field_notes(self, day: str = "", *, role: str = "", data: bytes | None = None) -> dict:
        """The visits of one day (today when empty; 'recent': the last 14 days), each with its farmer here and whether it is recorded.
        data: the workbook as a file, when it was not read from Google."""
        from sheet_advisories import has_amounts
        from sheet_import import read_workbook
        from sheet_notes import visits_in
        if str(role or "").strip().lower() not in ("", "admin"):
            raise PermissionError("Only Admin can read the agronomist's sheet")
        today = self._now().date()
        day = str(day or "").strip().lower()
        try:
            first = today - timedelta(days=14) if day == "recent" else datetime.strptime(day, "%Y-%m-%d").date() if day else today
        except ValueError:
            raise ValueError("the date must be like 2026-12-19, or recent") from None
        last = today if day == "recent" else first
        farmers, out = self.summaries(), []
        data = data or self.sheet.download()
        known = {p["sheet"].strip(): p["known_id"] for p in self.find_imported(read_workbook(data), guess=False) if p["sheet"]}
        for v in visits_in(data):
            v["known_id"] = known.get(v["tab"], "")
            if not first.isoformat() <= v["date"] <= last.isoformat():
                continue
            hits = self._farmer_of_row(v, farmers)
            v.pop("sheet_phone"), v.pop("known_id")
            one = hits[0] if len(hits) == 1 else None
            done = bool(one and self._one("SELECT visit_id FROM visits WHERE farmer_id=? AND visited_on=?", (one["farmer_id"], v["date"])))
            out.append({**v, "farmer_id": one["farmer_id"] if one else "", "already_recorded": done,
                        "message_has_product_doses": has_amounts(v["message"]),
                        "has_phone": bool(one and one["has_phone"]),
                        "problem": "" if one else "this farmer is not in the dashboard yet: import the sheet first" if not hits
                        else "more than one plot has this name: ask which one",
                        **({} if one or not hits else {"which": [{"farmer_id": f["farmer_id"], "plot": f["plot"]} for f in hits]})})
        return {"from": first.isoformat(), "to": last.isoformat(), "visits": out, "count": len(out)}

    def sheet_visits(self, data: bytes, *, role: str = "") -> list[dict]:
        """The newest visit of each plot in the last 14 days, and why it cannot be called. Nothing is saved."""
        out, seen, today = [], set(), self._now().date()
        from weathercall.call_packet import visit_max_age_days
        oldest = visit_max_age_days()
        for v in self.field_notes("recent", role=role, data=data)["visits"]:             # newest first
            if v["tab"] in seen or not v["observations"]:
                continue
            seen.add(v["tab"])
            sent = [e for e in self._logged("mock_trust_ai_events", v["farmer_id"]) if e.get("type") == "visit_completed"
                    and str(e.get("occurred_at"))[:10] == v["date"]] if v["already_recorded"] else []
            now = self._calls_simulated()
            again = bool(sent) and now is not None and all(e.get("simulated", now) is not now for e in sent)       # only simulated until now
            why = (v["problem"][:1].upper() + v["problem"][1:] + "." if v["problem"] else "Already recorded and sent." if v["already_recorded"] and not again
                   else "No phone number." if not v["has_phone"] and now is False else "")
            days = (today - datetime.strptime(v["date"], "%Y-%m-%d").date()).days
            if not why and days > oldest:                    # Connect would refuse it: say so before anybody is ticked
                why = f"The visit is older than {oldest} days: too late to call about."
            out.append({k: v[k] for k in ("tab", "name", "village", "plot", "date", "observations", "farmer_id")}
                       | {"why_not": why, "old": days > 1})
        return out

    @opens_once
    def fetch_sheet(self, data: bytes | None = None, *, role: str = "") -> dict:
        """'Fetch' (user, 23 Dec 2026): the observations and the product advisories of the sheet, to look at. Nothing is saved."""
        data = data or self.sheet.download()
        return {"visits": self.sheet_visits(data, role=role), **self.sheet_advisories(data, role=role)}

    @opens_once
    def trigger_sheet(self, visits: list, advisories: list, approved_by: str = "", data: bytes | None = None, *,
                      role: str = "", actor: str = "", recommendation: bool = True, scripts: dict | None = None, alerts: dict | None = None) -> dict:
        """'Trigger' (user, 23 Dec 2026): the chosen observations are recorded and the chosen advisories approved, and all are called at
        the same moment. The sheet is read again. A farmer with both is told both in one call."""
        visits, advisories = ([str(x) for x in dict.fromkeys(w)] if isinstance(w, list) else [] for w in (visits, advisories))
        if not 0 < len(visits) + len(advisories) <= 200:
            raise ValueError("choose at least one farmer")
        data = data or self.sheet.download()
        at = (self._now() + timedelta(seconds=30 + 5 * (len(visits) + len(advisories)))).isoformat(timespec="seconds")
        by_id = {v["farmer_id"]: v for v in self.sheet_visits(data, role=role) if v["farmer_id"]}
        called, left_out = [], []
        for fid in visits:
            v = by_id.get(fid)
            who = {"farmer_id": fid, "name": v["name"] if v else fid, "plot": v["plot"] if v else "", "what": "observations"}
            why = v["why_not"] if v else "There is no recent observation for this farmer in the sheet."
            if not why:
                try:
                    self.complete_visit(fid, "", v["observations"], role=role, actor=actor, visit_date=v["date"], call_at=at)
                    called.append(who)
                    continue
                except (ValueError, KeyError, PermissionError) as exc:
                    why = str(exc)
            left_out.append({**who, "why": why})
        if advisories:
            got = self.call_sheet_advisories(advisories, approved_by, data, role=role, actor=actor, at=at, recommendation=recommendation, scripts=scripts,
                                             alerts=alerts)
            called += [{**c, "what": "advisory"} for c in got["called"]]
            left_out += [{**c, "what": "advisory"} for c in got["left_out"]]
        rings_at = getattr(self.demo_mode, "rings_at", None)         # outside the calling hours: their next start (24 Dec 2026)
        waits = rings_at(datetime.fromisoformat(at)).isoformat(timespec="seconds") if called and rings_at else at
        return {"called": called, "left_out": left_out, "call_at": at if called else "", "real": self._calls_simulated() is False,
                "waits_until": waits if waits != at else ""}

    @opens_once
    def sheet_advisories(self, data: bytes | None = None, *, role: str = "") -> dict:
        """The newest product advisory of each plot in the agronomist's sheet, checked, with its farmer here. Nothing is saved.
        data: the workbook as a file, when it was not read from Google. blocked: nobody certain to call; alerts: shown, and the admin
        can call anyway (user, 24 Dec 2026). A dose that is not there is said to come from the agronomist, never made up."""
        from sheet_advisories import advisories_in
        from sheet_import import read_workbook
        if str(role or "").strip().lower() not in ("", "admin"):
            raise PermissionError("Only Admin can read the agronomist's sheet")
        farmers, out = self.summaries(), []
        data = data or self.sheet.download()
        known = {p["sheet"].strip(): p["known_id"] for p in self.find_imported(read_workbook(data), guess=False) if p["sheet"]}
        found = advisories_in(data)
        self.product_names.seen([i for a in found for i in a["steps"]])
        for a in found:
            a["problems"] += [f"{n} has no trade name, and the technical name is not said to the farmer. Write it in the sheet, or in Product names."
                              for n in self.product_names.nameless(a["steps"])]
            hits = self._farmer_of_row({**a, "known_id": known.get(a["tab"], "")}, farmers)
            a.pop("sheet_phone")
            one = hits[0] if len(hits) == 1 else None
            nobody = ("" if one else "More than one plot here has this name: ask which one." if hits
                      else "This farmer is not in the dashboard yet: import the sheet first.")
            alerts = list(a["problems"])
            for i in a["steps"]:
                if re.fullmatch(r"[\d.]*", i["dose"]):
                    i["dose"] = DOSE_LATER
                    alerts.append(f"The call says for {product_name(i)}: {DOSE_LATER}.")
            if nobody:
                a["problems"].insert(0, nobody)
            if a["advised_for"] and a["advised_for"] < self._now().date().isoformat():
                a["problems"].append(f"It was advised for {a['advised_for']}, which has passed.")
                alerts.append(a["problems"][-1])
            now = (self._record(one["farmer_id"]).get("prescription") or {}) if one else {}
            same = now.get("kind") != "custom" and [self._step_key(i) for i in now.get("items") or []] == [self._step_key(i) for i in a["steps"]]
            status = (now.get("status") or "draft") if same else "new"
            has_phone = bool(one and one["has_phone"])
            again = status == "approved" and self._told_in_the_other_mode(one["farmer_id"], now)      # only simulated until now
            why = ("The sheet needs a correction." if a["problems"] else "No phone number." if not has_phone and self._calls_simulated() is False
                   else "Already approved and sent." if status == "approved" and not again else "")
            if status == "approved" and not again:
                alerts.append("Already approved and sent. He would be called again.")
            blocked = nobody or ("" if a["steps"] else a["problems"][0]) or ("No phone number." if not has_phone and self._calls_simulated() is False else "")
            out.append({**a, "farmer_id": one["farmer_id"] if one else "", "has_phone": has_phone, "status": status, "why_not": why,
                        "blocked": blocked, "alerts": alerts,
                        "replaces_draft": status == "new" and now.get("status") == "draft" and bool(now.get("items") or now.get("notes"))})
        return {"advisories": out, "count": len(out), "real": self._calls_simulated() is False}

    @opens_once
    def call_sheet_advisories(self, farmer_ids: list, approved_by: str = "", data: bytes | None = None, *,
                              role: str = "", actor: str = "", at: str = "", recommendation: bool = True, scripts: dict | None = None,
                              alerts: dict | None = None) -> dict:
        """'Call all' (user, 23 Dec 2026): the chosen advisories of the sheet are saved, approved by the person who confirmed the list,
        and called together. The sheet is read again, so what is called is what is written there now. One that is not right is left
        out with the reason; the others go. scripts: what each farmer hears, as it was read on the page; else the one written for the list. alerts: for each farmer, the
        alerts the person saw when choosing to call anyway; one that is new since then stops the call."""
        wanted = [str(x) for x in farmer_ids or []] if isinstance(farmer_ids, list) else []
        if not wanted or len(wanted) > 200:
            raise ValueError("choose at least one farmer")
        got = self.sheet_advisories(data, role=role)
        by_id = {a["farmer_id"]: a for a in got["advisories"] if a["farmer_id"]}
        at = at or (self._now() + timedelta(seconds=30 + 5 * len(wanted))).isoformat(timespec="seconds")      # after the last one is saved
        called, left_out = [], [{"farmer_id": f, "name": f, "why": "There is no advisory for this farmer in the sheet."} for f in wanted if f not in by_id]
        for fid in dict.fromkeys(f for f in wanted if f in by_id):
            a = by_id[fid]
            who = {"farmer_id": fid, "name": a["name"], "plot": a["plot"]}
            seen = (alerts or {}).get(fid)
            seen = [str(x) for x in seen] if isinstance(seen, list) else []
            why = a["blocked"] if seen else " ".join(a["problems"]) or a["why_not"]
            if seen and not why and (new := [x for x in a["alerts"] if x not in seen]):
                why = f"New since the list was fetched: {' '.join(new)}"
            if not why:
                try:
                    saved = {"items": a["steps"], "notes": ""} if a["status"] == "new" else self._record(fid)["prescription"]
                    script = (str((scripts or {}).get(fid) or "").strip()
                              or self._scripts.get(self._script_key(saved["items"], saved["notes"], self._record(fid)["language"])))
                    self.save_advisory(fid, saved["items"], saved["notes"], role=role, actor=actor, recommendation=recommendation,
                                       spoken=script or None)      # unchanged: nothing is saved
                    if seen and self._record(fid)["prescription"]["status"] == "approved":      # Connect calls once for each version
                        self._exec("UPDATE advisories SET status='draft', version=version+1 WHERE advisory_id=?", (self._record(fid)["prescription"]["prescription_id"],))
                    self.approve_advisory(fid, approved_by, role=role, actor=actor, call_at=at, alerts=a["alerts"] if seen else None)
                    called.append(who)
                    continue
                except (ValueError, KeyError, PermissionError) as exc:
                    why = str(exc)
            left_out.append({**who, "why": why})
        return {"called": called, "left_out": left_out, "call_at": at if called else "", "real": got["real"]}

    @staticmethod
    def _step_key(i: dict) -> tuple:
        technical, brand = str(i.get("technical") or ""), str(i.get("product") or "")
        return (technical or brand, brand if technical else "", *(str(i.get(k) or "") for k in ("dose", "method", "timing")), i.get("same_tank") is True)

    def _visit_time(self, visit_date: str) -> str:
        """When the visit was: now, or the day given (a visit written down later keeps its own date)."""
        now = self._now()
        text = str(visit_date or "").strip()
        if not text:
            return self._stamp()
        try:
            day = datetime.strptime(text, "%Y-%m-%d").date()
        except ValueError:
            raise ValueError("the visit date must be like 2026-12-19") from None
        if day > now.date() or (now.date() - day).days > 60:
            raise ValueError("the visit date must be today or in the last 60 days")
        return self._stamp() if day == now.date() else f"{day.isoformat()}T18:00:00+05:30"

    def complete_visit(self, fid: str, agronomist: str = "", observations: str = "", *, role: str = "", actor: str = "",
                       visit_date: str = "", call_at: str = "") -> dict:
        rec = self._authorize(fid, role=role, actor=actor, write_kind="visit")
        now = self._visit_time(visit_date)
        with self.lock:                                      # pressed twice: the same visit, with the newest observations
            before = self._one("SELECT visit_id FROM visits WHERE farmer_id=? AND cycle_id=? AND visited_on=? AND status='done' ORDER BY done_at DESC",
                               (fid, rec["crop_cycle"]["cycle_id"], now[:10]))
            return self._save_visit(fid, rec, now, agronomist, observations, (before or {}).get("visit_id") or "", call_at)

    def _save_visit(self, fid: str, rec: dict, now: str, agronomist: str, observations: str, known: str, call_at: str = "") -> dict:
        visit = {"visit_id": known or "V-" + uuid.uuid4().hex[:8].upper(), "farmer_id": fid, "cycle_id": rec["crop_cycle"]["cycle_id"],
                 "agronomist": (agronomist or rec["team"]["agronomist"]).strip()[:60], "observations": observations.strip()[:2000],
                 "completed_at": now}
        self._upsert("visits", {"visit_id": visit["visit_id"], "farmer_id": fid, "farm_id": rec["farm"]["plot_id"],
                                "cycle_id": visit["cycle_id"], "visited_by": visit["agronomist"], "visited_on": now[:10],
                                "observation": visit["observations"], "status": "done", "done_at": now})
        self._exec(
            "INSERT INTO mock_advisory_meta(farmer_id, diagnosis, draft_observation, updated_at) VALUES(?,?,?,?) "
            "ON CONFLICT(farmer_id) DO UPDATE SET draft_observation=excluded.draft_observation, updated_at=excluded.updated_at",
            (fid, rec.get("draft_diagnosis") or "", visit["observations"], now),
        )
        event = {"event_id": "EV-" + uuid.uuid4().hex[:12].upper(), "type": "visit_completed", "occurred_at": now,
                 "farmer_id": fid, "cycle_id": visit["cycle_id"], "visit_id": visit["visit_id"],
                 "agronomist_name": visit["agronomist"], "delivery": "pending", "delivery_note": "",
                 "simulated": self._calls_simulated(), **({"call_at": call_at} if call_at else {})}
        self._log_event(event)
        self._deliver_later(event["event_id"])
        return {"visit": visit, "event": event, "again": bool(known)}

    def save_advisory(self, fid: str, items: list, notes: str = "", *, diagnosis: str | None = None,
                      observation: str | None = None, role: str = "", actor: str = "", kind: str = "product",
                      spoken: str | None = None, one_way: bool = False, follow_up: bool | None = None,
                      recommendation: bool | None = None) -> dict:
        """The advisory as typed. A change makes it a new draft version: it must be approved again before a call.
        kind 'product': steps with products, bought at the FPO, and maybe a message in notes; 'custom': only the message, no
        FPO (harvest in time, irrigation, fertigation; MoM 13 Dec 2026). The page has one form for both (23 Dec 2026). spoken: its translation, when the farmer speaks
        another language; for a recommendation, what the farmer hears about the products (24 Dec 2026; not said: as it was); one_way: the text is the whole call, only played (20 Dec 2026). follow_up: custom only,
        call the farmer again to ask whether he did it; not said: yes when a two-way text has an amount in it (23 Dec 2026).
        recommendation: products only, the farmer is told what the agronomist recommends, in a shorter call; not said: as it was, and
        yes for a new one (user, 23 Dec 2026)."""
        rec = self._authorize(fid, role=role, actor=actor, write_kind="advisory")
        kind = "custom" if str(kind or "").strip().lower() == "custom" else "product"
        if kind == "custom":
            items = []
        clean = []
        for n, i in enumerate(items or [], 1):
            if not isinstance(i, dict):
                continue
            step = {k: str(i.get(k) or "").strip()[:160] for k in ("product", "dose", "method", "timing")}
            technical = str(i.get("technical") or "").strip()[:160]
            if technical and not step["product"]:           # no brand: the technical name is the product's name
                step["product"], technical = technical, ""
            tank = tank_dose(step["dose"]) or str(i.get("dose_tank") or "").strip()[:40]    # worked out when it can be
            step.update({k: v for k, v in (("technical", technical), ("dose_tank", tank)) if v})
            if i.get("same_tank") is True and clean:        # goes in the tank after the one before it
                step["same_tank"] = True
            pq = i.get("purchase_quantity")
            pu = str(i.get("purchase_unit") or "").strip()[:30]
            if pq not in (None, ""):
                try:
                    pq_val = float(pq)
                except (TypeError, ValueError):
                    raise ValueError(f"purchase_quantity for {step['product'] or 'item'} must be a number") from None
                if pq_val <= 0:
                    raise ValueError(f"purchase_quantity for {step['product'] or 'item'} must be positive")
                step["purchase_quantity"] = int(pq_val) if pq_val.is_integer() else pq_val
            if pu:
                step["purchase_unit"] = normalize_unit(pu) or pu
            if any(_PHONE_IN_TEXT.search(str(v)) for v in step.values()):
                raise ValueError("no phone numbers in an advisory")
            if step["product"]:
                clean.append(step)
            elif any(step.values()):                        # it was left out of the call without a word
                raise ValueError(f"product {n} has no name")
        if kind == "product" and not clean:
            raise ValueError("an advisory needs at least one step with a product")
        notes = str(notes or "").strip()[:ADVICE_MAX]
        if kind == "custom" and not notes:
            raise ValueError("write the advice for the farmer first")
        if _PHONE_IN_TEXT.search(notes):
            raise ValueError("no phone numbers in an advisory")
        given, spoken = spoken is not None, str(spoken or "").strip()[:2 * ADVICE_MAX]
        one_way = bool(one_way) and kind == "custom"
        follow_up = kind == "custom" and (bool(_AN_AMOUNT.search(notes)) and not one_way if follow_up is None else bool(follow_up))
        if one_way:
            spoken = ""                                     # played as typed, in the language it was typed in
        if _PHONE_IN_TEXT.search(spoken):
            raise ValueError("no phone numbers in an advisory")
        was = rec["prescription"] or {}
        if recommendation is None:
            recommendation = was["recommendation"] if was.get("kind") == "product" and was["items"] else True   # an import makes an empty one
        recommendation = kind == "product" and bool(recommendation)
        if kind == "product":
            spoken = "" if not recommendation else spoken if given else was.get("spoken") or ""
        changed = notes != was.get("notes") or (kind == "product" and [self._step_key(i) for i in clean] != [self._step_key(i) for i in was.get("items") or []])
        if spoken and spoken == was.get("spoken") and changed:
            spoken = ""                                     # the advice changed: the old translation or script is not of these words
        diag = rec.get("draft_diagnosis") or "" if diagnosis is None else str(diagnosis).strip()[:250]
        if _PHONE_IN_TEXT.search(diag):
            raise ValueError("no phone numbers in an advisory diagnosis")
        obs = rec.get("draft_observation") or "" if observation is None else str(observation).strip()[:2000]
        if _PHONE_IN_TEXT.search(obs):
            raise ValueError("no phone numbers in observations")
        now = self._stamp()
        if diagnosis is not None or observation is not None:
            self._exec(
                "INSERT INTO mock_advisory_meta(farmer_id, diagnosis, draft_observation, updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(farmer_id) DO UPDATE SET diagnosis=excluded.diagnosis, draft_observation=excluded.draft_observation, updated_at=excluded.updated_at",
                (fid, diag, obs, now),
            )
        cur = rec["prescription"]
        old = [{**({"dose_tank": tank_dose(i.get("dose"))} if tank_dose(i.get("dose")) else {}), **i} for i in (cur or {}).get("items") or []]
        if (cur and old == clean and cur["notes"] == notes and cur.get("diagnosis", "") == diag
                and cur.get("kind", "product") == kind and cur.get("spoken", "") == spoken and cur.get("one_way", False) == one_way
                and cur.get("follow_up", False) == follow_up and cur.get("recommendation", False) == recommendation):
            return self._record(fid)["prescription"]
        rx_id = cur["prescription_id"] if cur else "RX-" + fid.rsplit("-F", 1)[-1]
        new_ver = (cur["version"] + 1) if cur else 1
        self._upsert("advisories", {"advisory_id": rx_id, "farmer_id": fid, "cycle_id": rec["crop_cycle"]["cycle_id"],
                                    "items": json.dumps(clean, ensure_ascii=False), "notes": notes, "status": "draft",
                                    "kind": kind, "spoken": spoken, "one_way": int(one_way), "follow_up": int(follow_up),
                                    "recommendation": int(recommendation),
                                    "version": new_ver, "approved_by": "", "approved_on": "",
                                    "source": "connect"})
        self.bills.mark_advisory_version_changed(fid, rx_id, new_ver)
        self.bills.clear_fpo_notifications(fid)
        return self._record(fid)["prescription"]

    def polish_field_notes(self, fid: str, *, notes: str, plot_id: str = "", role: str = "", actor: str = "",
                           mode: str = "") -> dict:
        """Clean up English field notes and extract structured advisory fields without altering or saving the form."""
        rec = self._authorize(fid, role=role, actor=actor, write_kind="field_notes")
        selected_plot = str(plot_id or "").strip()
        expected_plot = str((rec.get("farm") or {}).get("plot_id") or "").strip()
        if selected_plot and expected_plot and selected_plot != expected_plot:
            raise ValueError(f"Selected plot '{selected_plot}' does not match farmer plot '{expected_plot}'")
        raw = str(notes or "").strip()
        if not raw:
            raise ValueError("Enter or dictate field notes first")
        farmer_ctx = {
            "farmer_id": fid,
            "plot_id": expected_plot,
            "crop": (rec.get("crop_cycle") or {}).get("crop") or "",
            "stage": (rec.get("crop_cycle") or {}).get("stage") or "",
            "mode": mode if mode in ("advice", "advisory") else "",     # a custom advisory: keep it an instruction to the farmer
        }
        if self._ai_notes_fn is not None:
            raw_out = self._ai_notes_fn(raw, farmer_ctx=farmer_ctx)
            return validate_structured_notes(raw_out, original_notes=raw, provider="custom", model="test")
        return polish_notes_with_gemini(raw, farmer_ctx=farmer_ctx, env=self._env, opener=self._open)

    def set_farmer_fpo(self, fid: str, *, fpo_available: bool, fpo_operator: str = "", role: str = "", actor: str = "") -> dict:
        """Set whether an FPO is available for this farmer (and which operator). Updates FPO notifications if advisory is approved."""
        rec = self._authorize(fid, role=role, actor=actor, write_kind="advisory")
        if fpo_available:
            target = str(fpo_operator or "").strip()[:60] or str((rec.get("team") or {}).get("fpo_operator") or "").strip()
            if not target:
                ops = self.role_options().get("fpo_operators") or []
                if not ops:
                    raise ValueError("add an FPO first, or choose no FPO")
                target = ops[0]
            self._upsert("farmers", {"farmer_id": fid, "fpo_operator": target})
            updated = self._record(fid)
            if (updated.get("prescription") or {}).get("status") == "approved":
                self.bills.notify_fpo_advisory_approved(farmer=updated, advisory=updated.get("prescription"))
            return {"farmer_id": fid, "fpo_available": True, "fpo_operator": target}
        self._upsert("farmers", {"farmer_id": fid, "fpo_operator": ""})
        self.bills.clear_fpo_notifications(fid)
        return {"farmer_id": fid, "fpo_available": False, "fpo_operator": ""}

    def approve_advisory(self, fid: str, approved_by: str = "", notify: bool = True, *, role: str = "", actor: str = "",
                         fpo_available: bool | None = None, fpo_operator: str = "", call_at: str = "", alerts: list | None = None) -> dict:
        """Approves the advisory, notifies any assigned FPO, and sends 'prescription_approved' once per version."""
        rec = self._authorize(fid, role=role, actor=actor, write_kind="advisory")
        rx = rec["prescription"]
        was = (rx or {}).get("status")
        custom = (rx or {}).get("kind") == "custom"
        if not rx or not (rx["items"] or (custom and rx["notes"])):
            raise ValueError("write the advice first" if custom else "write the advisory steps first")
        by = str(approved_by or rec["team"]["agronomist"] or "").strip()[:60]
        if not by:
            raise ValueError("who approves it? (the agronomist)")
        text = "\n".join([rx["notes"] or "", rx.get("spoken") or "", *(str(v) for i in rx["items"] for v in i.values())])
        if blanks(text):                                    # a farmer was read "[confirmed amount per barrel]" (21 Dec 2026)
            raise ValueError(f"This is not filled in yet: {', '.join(blanks(text)[:4])}. Fill it in, then approve. Nobody is called.")
        if missing_doses(rx["items"]):
            raise ValueError(f"The dose is empty for {', '.join(missing_doses(rx['items'])[:4])}. Fill it in, then approve "
                             "(write - for a step that has no dose). Nobody is called.")
        self._check_script(rec)
        if custom and not rx.get("one_way"):                # one-way: the script is played as it is, whatever is in it
            self._check_language(rec)
        if fpo_available is not None and not custom:
            self.set_farmer_fpo(fid, fpo_available=bool(fpo_available), fpo_operator=fpo_operator, role=role, actor=actor)
        self._upsert("advisories", {"advisory_id": rx["prescription_id"], "status": "approved", "approved_by": by,
                                    "approved_on": self._now().date().isoformat()})
        updated = self._record(fid)
        if str(((updated.get("team") or {}).get("fpo_operator")) or "").strip() and not custom:
            self.bills.notify_fpo_advisory_approved(farmer=updated, advisory=updated["prescription"])
        else:                                           # a custom advisory has no products: nothing for the FPO
            self.bills.clear_fpo_notifications(fid)
        out = updated["prescription"]
        if notify and (was != "approved" or self._told_in_the_other_mode(fid, rx)):
            if not custom:
                self._exec("INSERT OR REPLACE INTO mock_fpo_orders(prescription_id, farmer_id, at, data) VALUES(?,?,?,?)",
                           (rx["prescription_id"], fid, self._stamp(), json.dumps({"status": "new", "notified_at": self._stamp()})))
            out = {**out, "event": self.send_advisory(fid, role=role, actor=actor, call_at=call_at, alerts=alerts)["event"]}
        return out

    def scripts_on(self) -> bool:
        """Whether a recommendation needs its spoken script before it is approved: when Gemini is set up here."""
        return self.script_fn is not None or product_script.ready(self._env)

    def _check_script(self, rec: dict) -> None:
        """The agent says the approved product script as it is, so it must have every product, number and unit of the table
        (user, 24 Dec 2026)."""
        rx = rec["prescription"]
        if rx.get("kind") == "custom" or not rx.get("recommendation") or not (rx.get("spoken") or self.scripts_on()):
            return
        if not rx.get("spoken"):
            raise ValueError("What the farmer will hear is not written yet. Press Write the script, read it, then approve. Nobody is called.")
        why = product_script.problem(self.product_names.named(rx["items"]), rx["notes"], rx["spoken"], rec["language"], self._now().date())
        if why:
            raise ValueError(f"What the farmer will hear does not match the product table: {why}. Correct it, or press Write again. Nobody is called.")

    def _script_key(self, items: list, notes: str, lang: str) -> str:
        return json.dumps([[[*self._step_key(i), product_script.say_name(i, lang)] for i in self.product_names.named(items)], str(notes or "").strip(), lang], ensure_ascii=False)

    def write_product_script(self, fid: str, items: list | None = None, notes: str = "", *, save: bool = False, again: bool = False,
                             role: str = "", actor: str = "") -> dict:
        """What the farmer will hear about these products, in his language, checked against them, for the agronomist to read. Nothing is
        approved here. save: of the saved draft, and kept with it (the chat tool). again: written anew, not the one from before."""
        rec = self._authorize(fid, role=role, actor=actor, write_kind="advisory")
        rx, lang = rec["prescription"] or {}, rec["language"]
        if save:
            items, notes = rx.get("items") or [], rx.get("notes") or ""
        items = [i for i in items or [] if isinstance(i, dict) and (str(i.get("product") or "").strip() or str(i.get("technical") or "").strip())]
        items = self.product_names.named(items)
        notes = str(notes or "").strip()[:ADVICE_MAX]
        name = LANGUAGE_NAMES.get(lang, "")
        if not items:
            raise ValueError("there is no product in the table")
        if missing_doses(items):
            raise ValueError(f"The dose is empty for {', '.join(missing_doses(items)[:4])}. Fill it in first (write - for a step that has no dose).")
        if not self.scripts_on():
            return {"needed": False, "language": name, "spoken": ""}
        today, key = self._now().date(), self._script_key(items, notes, lang)
        saved = rx.get("spoken") if rx.get("kind") != "custom" and self._script_key(rx.get("items") or [], rx.get("notes") or "", lang) == key else ""
        text = "" if again else saved or self._scripts.get(key, "")
        if not text or product_script.problem(items, notes, text, lang, today):
            try:
                text = (self.script_fn or (lambda i, n, language: product_script.write(i, n, language=language, today=today, env=self._env, opener=self._open)))(items, notes, lang)
            except ScriptError as exc:
                raise ValueError(f"The script could not be written ({exc}). Try again, or type it yourself.") from None
            if len(self._scripts) > 500:
                self._scripts.clear()
            self._scripts[key] = text
        if save and text != rx.get("spoken"):
            self.save_advisory(fid, items, notes, spoken=text, recommendation=True, role=role, actor=actor)
        return {"needed": True, "language": name, "spoken": text}

    def _check_language(self, rec: dict) -> None:
        """The farmer hears the approved words exactly, so they must be in his language, or have a translation that the
        agronomist has read (user, 20 Dec 2026)."""
        rx, lang = rec["prescription"], rec["language"]
        typed, name = text_language(rx["notes"]), LANGUAGE_NAMES.get(lang, "another language")
        if typed != lang and text_language(rx.get("spoken") or "") != lang:
            raise ValueError(f"The advice is in {LANGUAGE_NAMES[typed]}, but the farmer speaks {name}. Press Translate, read it, then approve.")
        if typed != lang and translation_problem(rx["notes"], rx["spoken"], lang):
            raise ValueError(f"The {name} text does not match the advice: {translation_problem(rx['notes'], rx['spoken'], lang)}. "
                             "Correct it, or press Translate again.")

    def translate_advisory(self, fid: str, notes: str = "", *, save: bool = False, role: str = "", actor: str = "") -> dict:
        """The advice in the farmer's language, for the agronomist to read. Nothing is approved here. save: keep it with the
        saved draft (the chat tool, which has no form)."""
        rec = self._authorize(fid, role=role, actor=actor, write_kind="advisory")
        rx = rec["prescription"] or {}
        text = str(rx.get("notes") or "" if save else notes or "").strip()[:ADVICE_MAX]
        if not text:
            raise ValueError("write the advice first")
        lang = rec["language"]
        if text_language(text) == lang or (save and rx.get("one_way")):
            return {"needed": False, "language": LANGUAGE_NAMES.get(lang, ""), "spoken": ""}
        try:
            spoken = (self.translate_fn or (lambda t, language: translate_advice(t, language=language, env=self._env, opener=self._open)))(text, lang)
        except ScriptError as exc:
            raise ValueError(f"It could not be translated ({exc}). Try again, or type the advice in {LANGUAGE_NAMES.get(lang, 'his language')}.") from None
        if save and rx.get("kind") == "custom":
            self.save_advisory(fid, [], rx["notes"], kind="custom", spoken=spoken, one_way=rx.get("one_way", False),
                               follow_up=rx.get("follow_up", False), role=role, actor=actor)
        return {"needed": True, "language": LANGUAGE_NAMES.get(lang, ""), "spoken": spoken}

    def _calls_simulated(self) -> bool | None:
        """What the page's Real / Simulated switch is on; None without a switch."""
        return None if self.demo_mode is None else not self.demo_mode.status()["real"]

    def _told_in_the_other_mode(self, fid: str, rx: dict) -> bool:
        """This version was sent while calls were simulated and they are real now (or the other way round): approving it
        again sends it again (user, 20 Dec 2026). Connect still refuses one that really rang already."""
        now = self._calls_simulated()
        if now is None:
            return False
        sent = [e for e in self._logged("mock_trust_ai_events", fid) if e.get("type") == "prescription_approved"
                and e.get("prescription_id") == rx["prescription_id"] and e.get("prescription_version") == rx.get("version")]
        return bool(sent) and all(e.get("simulated") is not now for e in sent)

    # -- the FPO (ACK-118) -----------------------------------------------------------------------------------------------
    # -- each FPO's email, for its bill reminders (T+1 rule, MoM 13 Dec 2026) --------------------------------------------
    def fpo_email(self, operator: str) -> str:
        r = self._one("SELECT email FROM mock_fpo_contacts WHERE operator=?", (str(operator or "").strip(),)) if operator else None
        return (r or {}).get("email") or ""

    def set_fpo_email(self, operator: str, email: str) -> dict:
        operator, email = str(operator or "").strip()[:60], str(email or "").strip()[:120]
        if not operator:
            raise ValueError("which FPO operator?")
        if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise ValueError("that is not an email address")
        self._exec("INSERT INTO mock_fpo_contacts(operator, email, updated_at) VALUES(?,?,?) ON CONFLICT(operator) "
                   "DO UPDATE SET email=excluded.email, updated_at=excluded.updated_at", (operator, email, self._stamp()))
        return {"operator": operator, "email": email}

    def fpo_orders(self) -> list[dict]:
        """What the FPO sees: each approved prescription, its products, and whether the products are ready."""
        out = []
        for o in self._rows("SELECT * FROM mock_fpo_orders ORDER BY at DESC"):
            rec = self._record(o["farmer_id"])
            if not rec:
                continue
            rx, data = rec["prescription"] or {}, json.loads(o["data"] or "{}")
            out.append({"prescription_id": o["prescription_id"], "farmer_id": o["farmer_id"], "farmer": rec["name"],
                        "village": rec["location"].get("village", ""), "crop": rec["crop_cycle"].get("crop", ""),
                        "items": rx.get("items") or [], "rx_status": rx.get("status"), "notified_at": o["at"], **data})
        return out

    def fpo_ready(self, prescription_id: str, bill_amount, fulfilment: str = "pickup", ready_on: str = "") -> dict:
        """The FPO has the products ready: records the bill and sends a signed 'bill_ready' event to Agrythm Connect,
        which calls the farmer: products ready, the bill, pickup or delivery."""
        o = self._one("SELECT * FROM mock_fpo_orders WHERE prescription_id=?", (prescription_id,))
        if not o:
            raise KeyError(prescription_id)
        try:
            amount = round(float(str(bill_amount).replace(",", "").replace("₹", "").strip()), 2)
        except ValueError:
            raise ValueError("bill amount must be a number of rupees")
        if amount <= 0:
            raise ValueError("bill amount must be more than 0")
        fulfilment = "delivery" if str(fulfilment).strip().lower() == "delivery" else "pickup"
        rec = self._record(o["farmer_id"])
        data = {**json.loads(o["data"] or "{}"), "status": "ready", "bill_amount": f"{amount:g}", "fulfilment": fulfilment,
                "ready_on": str(ready_on or self._now().date().isoformat())[:10], "ready_at": self._stamp()}
        self._exec("UPDATE mock_fpo_orders SET data=? WHERE prescription_id=?", (json.dumps(data), prescription_id))
        event = {"event_id": "EV-" + uuid.uuid4().hex[:12].upper(), "type": "bill_ready", "occurred_at": self._stamp(),
                 "farmer_id": o["farmer_id"], "cycle_id": rec["crop_cycle"]["cycle_id"], "prescription_id": prescription_id,
                 "visit_id": "", "agronomist_name": rec["team"].get("agronomist", ""), "bill_amount": data["bill_amount"],
                 "fulfilment": fulfilment, "ready_on": data["ready_on"], "fpo_name": rec["team"].get("fpo_operator", ""),
                 "delivery": "pending", "delivery_note": ""}
        self._log_event(event)
        self._deliver_later(event["event_id"])
        return {"order": data, "event": event}

    def send_advisory(self, fid: str, *, role: str = "", actor: str = "", call_at: str = "", alerts: list | None = None) -> dict:
        """The approved advisory is ready: sends a signed 'prescription_approved' event to Agrythm Connect, which calls the
        farmer with the advisory agent and reads it out. alerts: called in spite of these; kept here with who did it."""
        rec = self._authorize(fid, role=role, actor=actor, write_kind="advisory")
        rx = rec["prescription"] or {}
        if rx.get("status") != "approved" or not (rx.get("items") or (rx.get("kind") == "custom" and rx.get("notes"))):
            raise ValueError("this farmer has no approved advisory: approve it first")
        now = self._stamp()
        event = {"event_id": "EV-" + uuid.uuid4().hex[:12].upper(), "type": "prescription_approved", "occurred_at": now,
                 "farmer_id": fid, "cycle_id": rec["crop_cycle"]["cycle_id"], "prescription_id": rx["prescription_id"],
                 "visit_id": "", "agronomist_name": rx.get("approved_by") or rec["team"]["agronomist"],
                 "prescription_version": rx.get("version"), "simulated": self._calls_simulated(),
                 "delivery": "pending", "delivery_note": "", **({"call_at": call_at} if call_at else {}),
                 **({"called_in_spite_of": alerts, "called_by": actor or role or "admin"} if alerts else {})}
        self._log_event(event)
        self._deliver_later(event["event_id"])
        return {"event": event}

    def resend(self, event_id: str) -> dict:
        if not self._logged("mock_trust_ai_events", event_id=event_id):
            raise KeyError(event_id)
        self._deliver_later(event_id)
        return {"event_id": event_id, "delivery": "pending"}

    def _deliver_later(self, event_id: str) -> None:
        if self.background:
            threading.Thread(target=self.deliver, args=(event_id,), daemon=True).start()
        else:
            self.deliver(event_id)

    def deliver(self, event_id: str) -> str:
        """Sends the event to Agrythm Connect, signed. Records 'delivered', 'failed' or 'not sent' with a short reason."""
        found = self._logged("mock_trust_ai_events", event_id=event_id)
        if not found:
            return "unknown event"
        ev = found[0]
        payload = {k: ev.get(k, "") for k in ("event_id", "type", "occurred_at", "farmer_id", "cycle_id", "visit_id",
                                              "prescription_id", "agronomist_name")}
        payload.update({k: ev[k] for k in ("bill_amount", "fulfilment", "ready_on", "fpo_name", "prescription_version", "call_at") if k in ev})
        if not self.events_url:
            status, note = "not sent", "CONNECT_EVENTS_URL is not set"
        elif not self.secret:
            status, note = "not sent", "TRUST_AI_WEBHOOK_SECRET is not set"
        else:
            body = json.dumps(payload).encode()
            req = urllib.request.Request(self.events_url, data=body, method="POST",
                                         headers={"Content-Type": "application/json", "X-TrustAI-Signature": sign(self.secret, body)})
            try:
                host = (urllib.parse.urlparse(self.events_url).hostname or "").lower()
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({})).open if (self._open is urllib.request.urlopen and host in ("127.0.0.1", "localhost")) else self._open
                with opener(req, timeout=20) as r:
                    status, note = "delivered", f"HTTP {r.status}"
                    try:
                        answer = json.loads(r.read() or b"{}")
                    except (AttributeError, TypeError, ValueError):
                        answer = {}
                if isinstance(answer, dict) and answer.get("duplicate_of"):      # another call tells this: no second line for it
                    self._exec("DELETE FROM mock_trust_ai_events WHERE event_id=?", (event_id,))
                    return "duplicate"
            except urllib.error.HTTPError as exc:
                status, note = "failed", f"HTTP {exc.code}"
            except Exception as exc:
                status, note = "failed", type(exc).__name__
        ev.update({"delivery": status, "delivery_note": note, "delivered_at": self._stamp()})
        self._log_event(ev)
        return status

    # -- the API Agrythm Connect uses ---------------------------------------------------------------------------------------
    def authorized(self, header: str) -> bool:
        if not self.token:
            return True
        sent = header[7:].strip() if header.lower().startswith("bearer ") else ""
        return bool(sent) and hmac.compare_digest(sent.encode(), self.token.encode())

    def context(self, fid: str) -> dict | None:
        """Everything Agrythm Connect may use for a call, for this farmer's current crop cycle. The only place the phone leaves."""
        rec = self._record(fid)
        if not rec:
            return None
        visits = self._visits(fid)
        return {"farmer": {"farmer_id": fid, "name": rec["name"], "language": rec["language"], "phone": self._phone_for_call(rec),
                           "consent": rec["consent"], "active": rec["active"], "is_demo": rec["is_demo"],
                           # demo farmers only: which result their simulated call gives (demo_data.json call_scenario)
                           "call_scenario": (self.demo.get(fid) or {}).get("call_scenario", "") if rec["is_demo"] else ""},
                "location": {**rec["location"], "plot": "/".join(str(x) for x in (rec["location"].get("survey_no"),
                             (rec.get("land_record") or {}).get("hissa_no")) if x)},
                "farm": rec["farm"], "crop_cycle": rec["crop_cycle"], "team": rec["team"],
                "prescription": rec["prescription"] and {**rec["prescription"], "items": self.product_names.named(rec["prescription"]["items"])},
                "last_visit": visits[-1] if visits else None,
                "context_version": self._stamp()}

    def record_outcome(self, data: dict) -> dict:
        """Agrythm Connect's result for one call. Kept and shown on the farmer's timeline. Phone numbers are refused."""
        if not isinstance(data, dict) or not data.get("farmer_id") or not data.get("event_id"):
            raise ValueError("farmer_id and event_id are required")
        text = " ".join(str(data.get(k) or "") for k in ("summary", "farmer_issue", "next_action"))
        if _PHONE_IN_TEXT.search(text):
            raise ValueError("an outcome must not carry a phone number")
        row = {k: data.get(k) for k in ("event_id", "cycle_id", "farmer_id", "call_type", "status", "outcome",
                                        "acknowledged", "farmer_issue", "callback_time", "summary", "next_action",
                                        "call_id", "at")}
        row["received_at"] = self._stamp()
        self._exec("INSERT OR REPLACE INTO mock_trust_ai_outcomes(event_id, farmer_id, at, data) VALUES(?,?,?,?)",
                   (row["event_id"], row["farmer_id"], row["received_at"], json.dumps(row, ensure_ascii=False)))
        return {"ok": True}

    # -- Connect Case State & Actions proxy (shown inside Mock Trust AI dashboard) -----------------------------------
    def _connect_headers(self, actor_id: str = "trust_ai_ops", actor_role: str = "ops_manager") -> dict:
        hdrs = {"Content-Type": "application/json"}
        if self.connect_token:
            hdrs["X-API-Token"] = self.connect_token
        try:
            from weathercall.server import create_session_token
            hdrs["Authorization"] = f"Bearer {create_session_token(actor_id, role=actor_role)}"
        except Exception:
            if self.connect_token:
                hdrs["Authorization"] = f"Bearer {self.connect_token}"
        return hdrs

    def _connect_req(self, method: str, path: str, data: dict | None = None, *,
                     actor_id: str = "trust_ai_ops", actor_role: str = "ops_manager"):
        if not self.connect_base:
            raise ConnectApiError(503, "CONNECT_BASE_URL is not configured")
        body = json.dumps(data).encode() if data is not None else None
        req = urllib.request.Request(
            self.connect_base + path,
            data=body,
            method=method,
            headers=self._connect_headers(actor_id=actor_id, actor_role=actor_role),
        )
        try:
            host = (urllib.parse.urlparse(self.connect_base).hostname or "").lower()
            if self._open is urllib.request.urlopen and host in ("127.0.0.1", "localhost"):
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
            else:
                opener = self._open
            with opener(req, timeout=10) as r:
                return json.loads(r.read().decode() or "{}")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode() if exc.fp else ""
            try:
                err_msg = json.loads(raw).get("error") or f"HTTP {exc.code}"
            except ValueError:
                err_msg = raw or f"HTTP {exc.code}"
            raise ConnectApiError(exc.code, err_msg) from None
        except Exception as exc:
            raise ConnectApiError(502, f"Connect unavailable ({type(exc).__name__})") from None

    def farmer_cases(self, fid: str, *, role: str = "", actor: str = "") -> dict:
        default_agro, _ = self._authorize_light(fid, role=role, actor=actor)
        if not self.connect_base:
            return {"available": False, "default_owner": default_agro, "cases": [], "owners": []}
        pool = ThreadPoolExecutor(4)                         # asked at the same time, not one after the other
        try:
            asked_owners = pool.submit(self._connect_req, "GET", "/api/cases/owners")
            asked_deleted = pool.submit(self._deleted_calls)
            summary_list = self._connect_req("GET", f"/api/cases?farmer_id={urllib.parse.quote(fid)}")
            owners = asked_owners.result()
            mine = [c for c in self._own_cases(fid, summary_list if isinstance(summary_list, list) else []) if c.get("case_id")]
            detailed = list(pool.map(lambda c: self._whole_case(c, default_agro), mine))
            deleted = asked_deleted.result()                 # the page leaves these calls out
        except ConnectApiError as exc:
            return {"available": False, "error": exc.message, "default_owner": default_agro, "cases": [], "owners": []}
        finally:
            pool.shutdown(wait=False)
        owners_list = list(owners) if isinstance(owners, list) else []
        if default_agro and not any(o.get("owner") == default_agro for o in owners_list):
            owners_list.insert(0, {"owner": default_agro, "role": "agronomist"})
        if deleted:
            self._forget_calls([o["event_id"] for o in self._logged("mock_trust_ai_outcomes", fid) if o.get("event_id") in set(deleted)])
        return {"available": True, "default_owner": default_agro, "cases": detailed, "owners": owners_list, "deleted_calls": deleted}

    def _whole_case(self, c: dict, default_agro: str) -> dict:
        """One case with its history; a case nobody owns goes to the farmer's agronomist."""
        cid = str(c["case_id"])
        if default_agro and not (c.get("assigned_owner") or "").strip() and c.get("call_state") != "S14":
            try:
                self._connect_req(
                    "POST",
                    f"/api/cases/{urllib.parse.quote(cid)}/assign",
                    {"owner": default_agro, "reason": "Auto-assigned default owner (agronomist)"},
                    actor_id="trust_ai_admin",
                    actor_role="ops_manager",
                )
            except ConnectApiError:
                pass
        try:
            full = self._connect_req("GET", f"/api/cases/{urllib.parse.quote(cid)}")
        except ConnectApiError:
            return c
        full.setdefault("farmer_name", c.get("farmer_name") or "")
        full.setdefault("outcome", c.get("outcome") or "")
        return full

    def connect_case_action(self, case_id: str, action: str, data: dict) -> dict:
        allowed = {"assign", "resolve", "close", "reopen", "approve-stop", "cancel-callback"}
        if action not in allowed:
            raise ValueError(f"unsupported case action: {action}")
        actor_role = "ops_manager"
        actor_id = str(data.get("actor_id") or "trust_ai_ops").strip() or "trust_ai_ops"
        if action in ("resolve", "close"):
            case = self._connect_req("GET", f"/api/cases/{urllib.parse.quote(case_id)}")
            actor_id = str(data.get("actor_id") or case.get("assigned_owner") or actor_id).strip()
            actor_role = "assigned_owner"
        return self._connect_req(
            "POST",
            f"/api/cases/{urllib.parse.quote(case_id)}/{action}",
            data,
            actor_id=actor_id,
            actor_role=actor_role,
        )

    def connect_resume_calls(self, fid: str, data: dict) -> dict:
        actor_id = str(data.get("actor_id") or "trust_ai_ops").strip() or "trust_ai_ops"
        return self._connect_req(
            "POST",
            f"/api/farmers/{urllib.parse.quote(fid)}/resume",
            data,
            actor_id=actor_id,
            actor_role="ops_manager",
        )

    def connect_assign_farmer_owner(self, fid: str, data: dict) -> dict:
        owner = str(data.get("owner") or "").strip()
        if not owner:
            raise ValueError("owner is required")
        reason = str(data.get("reason") or "Assigned via Trust AI").strip()
        actor_id = str(data.get("actor_id") or "trust_ai_ops").strip() or "trust_ai_ops"
        cases = self._connect_req("GET", f"/api/cases?farmer_id={urllib.parse.quote(fid)}")
        active = [c for c in (cases if isinstance(cases, list) else []) if c.get("call_state") != "S14"]
        if not active:
            raise ValueError("No open Connect cases to assign for this farmer")
        updated = []
        for c in active:
            cid = str(c.get("case_id") or "")
            if cid:
                updated.append(self._connect_req(
                    "POST",
                    f"/api/cases/{urllib.parse.quote(cid)}/assign",
                    {"owner": owner, "reason": reason},
                    actor_id=actor_id,
                    actor_role="ops_manager",
                ))
        return {"farmer_id": fid, "owner": owner, "updated_count": len(updated), "cases": updated}

    # -- ACK-121 FPO bills, admin reassignment, notifications & reminders -----------------------------------------------
    def _send_bill_ready_event(self, rec: dict, bill: dict) -> dict | None:
        """Send a signed 'bill_ready' event to Agrythm Connect so FPO-verified/approved bills trigger the Connect call immediately."""
        if not self.events_url or not bill or bill.get("status") != "Products Ready":
            return None
        event_id = f"EV-BILL-{bill['bill_id']}"
        if self._logged("mock_trust_ai_events", event_id=event_id):
            return None
        rx = rec.get("prescription") or {}
        amount = bill.get("total_cost")
        bill_amount = f"{float(amount):g}" if amount not in (None, "") else ""
        event = {
            "event_id": event_id,
            "type": "bill_ready",
            "occurred_at": self._stamp(),
            "farmer_id": rec["farmer_id"],
            "cycle_id": (rec.get("crop_cycle") or {}).get("cycle_id") or "",
            "prescription_id": str(bill.get("advisory_id") or rx.get("prescription_id") or ""),
            "visit_id": "",
            "agronomist_name": (rec.get("team") or {}).get("agronomist") or "",
            "bill_amount": bill_amount,
            "fulfilment": bill.get("fulfilment_mode") or "pickup",
            "ready_on": bill.get("delivery_date") or self._now().date().isoformat(),
            "fpo_name": (rec.get("team") or {}).get("fpo_operator") or "",
            "delivery": "pending",
            "delivery_note": "",
        }
        self._log_event(event)
        self._deliver_later(event_id)
        return event

    def submit_fpo_bill(self, fid: str, data: dict, *, role: str = "", actor: str = "") -> tuple[dict, bool]:
        rec = self._authorize(fid, role=role, actor=actor, write_kind="bill_submit")
        bill, dup = self.bills.save_bill(
            farmer=rec,
            advisory=rec.get("prescription"),
            fulfilment_mode=str(data.get("fulfilment_mode") or ""),
            delivery_date=str(data.get("delivery_date") or ""),
            image_data=str(data.get("image_data") or ""),
            filename=str(data.get("filename") or ""),
            content_type=str(data.get("content_type") or ""),
            idempotency_key=str(data.get("idempotency_key") or ""),
            ocr_text_override=str(data.get("ocr_text_override") or ""),
        )
        if not dup and bill.get("status") == "Products Ready":
            self._send_bill_ready_event(rec, bill)
        return bill, dup

    def approve_fpo_bill(self, bill_id: str, data: dict, *, role: str = "", actor: str = "") -> dict:
        bill = self.bills.get_bill(bill_id)
        if not bill:
            raise KeyError(bill_id)
        rec = self._authorize(bill["farmer_id"], role=role or "agronomist", actor=actor, write_kind="bill_approve")
        updated = self.bills.approve_bill(
            bill_id,
            actor=actor,
            role=role or "agronomist",
            farmer=rec,
            advisory=rec.get("prescription"),
            items=data.get("items") if isinstance(data.get("items"), list) else None,
            total_cost=data.get("total_cost"),
            fulfilment_mode=str(data.get("fulfilment_mode") or ""),
            delivery_date=data.get("delivery_date"),
            reason=str(data.get("reason") or ""),
            acknowledge_version_change=bool(data.get("acknowledge_version_change")),
        )
        if updated.get("status") == "Products Ready":
            self._send_bill_ready_event(rec, updated)
        return updated

    def reject_fpo_bill(self, bill_id: str, data: dict, *, role: str = "", actor: str = "") -> dict:
        bill = self.bills.get_bill(bill_id)
        if not bill:
            raise KeyError(bill_id)
        rec = self._authorize(bill["farmer_id"], role=role or "agronomist", actor=actor, write_kind="bill_approve")
        return self.bills.reject_bill(
            bill_id,
            actor=actor,
            role=role or "agronomist",
            farmer=rec,
            reason=str((data or {}).get("reason") or ""),
        )

    def admin_overview(self, *, role: str = "", actor: str = "") -> dict:
        """Single fast batch payload for Admin Overview (all farmers, bills, and Connect cases grouped by farmer_id)."""
        if role and role != "admin":
            raise PermissionError("Admin Overview is only available in Admin Panel")
        # Connect is asked for its calls and its cases while our own tables are read: the page waits for the slowest, not for all
        pool = ThreadPoolExecutor(2)
        asked = [pool.submit(self._connect_req, "GET", p) for p in ("/api/calls?limit=500", "/api/cases")] if self.connect_base else []
        pool.shutdown(wait=False)
        farmers = self.summaries()
        bills = self.bills.list_bills(photos=False)
        cases_by_farmer: dict[str, list[dict] | None] = {f["farmer_id"]: None for f in farmers}
        calls_today = None                                   # calls really placed today, one per call (not per visit or advisory)
        if asked:
            try:
                today, mine = self._now().date().isoformat(), {f["farmer_id"] for f in farmers}
                logs = asked[0].result()
                calls_today = sum(1 for c in (logs if isinstance(logs, list) else [])
                                  if c.get("call_date") == today and c.get("status") not in ("In Queue", "Cancelled", "Skipped")
                                  and mine & set(c.get("farmer_ids") or [c.get("farmer_id")]))
            except (ConnectApiError, AttributeError, TypeError):
                pass
            try:
                all_cases = asked[1].result()
                found: dict[str, list[dict]] = {}
                for c in (all_cases if isinstance(all_cases, list) else []):
                    found.setdefault(str(c.get("farmer_id") or ""), []).append(c)
                added = {r["farmer_id"]: r["created_at"] or "" for r in self._rows("SELECT farmer_id, created_at FROM farmers")}
                cases_by_farmer = {i: self._own_cases(i, found.get(i, []), added.get(i, "")) for i in cases_by_farmer}
            except ConnectApiError:
                pass                                         # None: the page says Connect is offline
        there = {f["farmer_id"] for f in farmers}
        bills = [b for b in bills if b.get("farmer_id") in there]          # a deleted farmer's bill waits for nobody
        return {"farmers": farmers, "bills": bills, "cases_by_farmer": cases_by_farmer, "calls_today": calls_today}

    def list_fpo_bills(self, *, farmer_id: str = "", role: str = "", actor: str = "") -> list[dict]:
        r = str(role or "").strip().lower()
        a = str(actor or "").strip()
        if farmer_id:
            self._authorize_light(farmer_id, role=r, actor=a)
            return self.bills.list_bills(farmer_id=farmer_id)
        if r == "agronomist":
            if not a:
                return []
            return self.bills.list_bills(agronomist=a)
        if r == "fpo":
            if not a:
                return []
            approved_fids = {f["farmer_id"] for f in self.summaries(role="fpo", actor=a)}
            return [b for b in self.bills.list_bills(fpo_operator=a) if b["farmer_id"] in approved_fids]
        return self.bills.list_bills()

    def reassign_farmer_agronomist(self, fid: str, new_agronomist: str, reason: str = "", *, role: str = "", actor: str = "") -> dict:
        r = str(role or "").strip().lower()
        if r and r != "admin":
            raise PermissionError("Only Admin can reassign a farmer to another agronomist")
        rec = self._record(fid)
        if not rec:
            raise KeyError(fid)
        target = str(new_agronomist or "").strip()[:60]
        if not target:
            raise ValueError("agronomist is required")
        prev = str((rec.get("team") or {}).get("agronomist") or "").strip()
        self._keep_agronomist(prev, target)              # one whose last farmer moved away stays on the list
        self._upsert("farmers", {"farmer_id": fid, "agronomist": target})
        self.bills.reassign_farmer(fid, target)
        reassigned_cases = 0
        if self.connect_base:
            try:
                cases = self._connect_req("GET", f"/api/cases?farmer_id={urllib.parse.quote(fid)}")
                # Transfer open cases only; preserve closed (S14) and completed (S04) case history
                open_c = [c for c in (cases if isinstance(cases, list) else []) if c.get("call_state") not in ("S04", "S14")]
                for c in open_c:
                    cid = str(c.get("case_id") or "")
                    if cid:
                        self._connect_req(
                            "POST",
                            f"/api/cases/{urllib.parse.quote(cid)}/assign",
                            {"owner": target, "reason": reason or f"Admin reassigned farmer from {prev or 'unassigned'} to {target}"},
                            actor_id=actor or "admin",
                            actor_role="ops_manager",
                        )
                        reassigned_cases += 1
            except ConnectApiError:
                pass
        return {
            "farmer_id": fid,
            "previous_agronomist": prev,
            "agronomist": target,
            "reassigned_open_cases": reassigned_cases,
        }

    def check_delivery_followups(self, *, delivery_resolver=None) -> list[dict]:
        return self.bills.check_delivery_followups(get_farmer_fn=self._record, delivery_resolver=delivery_resolver)

    def trigger_delivery_followup(
        self,
        bill_id: str,
        *,
        delivered: bool | None = None,
        force: bool = True,
        role: str = "",
        actor: str = "",
    ) -> dict:
        bill = self.bills.get_bill(bill_id)
        if not bill:
            raise KeyError(bill_id)
        rec = self._authorize(bill["farmer_id"], role=role, actor=actor, write_kind="advisory")
        res = self.bills.run_delivery_followup(
            bill_id,
            farmer=rec,
            advisory=rec.get("prescription"),
            delivered=delivered,
            force=force,
        )
        if not res:
            raise RuntimeError("No pending delivery follow-up call for this bill")
        return res

    def notifications(self, *, role: str = "", actor: str = "") -> dict:
        r = str(role or "").strip().lower()
        a = str(actor or "").strip()
        items: list[dict] = []
        farmers_by_id = {f["farmer_id"]: f for f in self.summaries()}
        if r == "fpo":
            if not a:
                return {"unread_count": 0, "items": []}
            for n in self.bills.list_fpo_notifications(fpo_operator=a, include_resolved=False):
                fmeta = farmers_by_id.get(n["farmer_id"]) or {}
                is_rejected = str(n["notif_id"]).startswith("FPO-REJ-")
                items.append({
                    "kind": "fpo_bill_rejected" if is_rejected else "fpo_advisory_approved",
                    "id": n["notif_id"],
                    "farmer_id": n["farmer_id"],
                    "farmer_name": fmeta.get("name") or n["farmer_id"],
                    "fpo_operator": n["fpo_operator"],
                    "advisory_id": n["advisory_id"],
                    "advisory_version": n["advisory_version"],
                    "title": n["title"],
                    "message": n["message"],
                    "action_label": "Upload Corrected Bill" if is_rejected else "Upload Bill",
                    "created_at": n["created_at"],
                })
            return {"unread_count": len(items), "items": items}
        bill_notifs = self.bills.list_notifications(agronomist=a if r == "agronomist" else "", include_resolved=False)
        for n in bill_notifs:
            fmeta = farmers_by_id.get(n["farmer_id"]) or {}
            b = self.bills.get_bill(n["bill_id"])
            rem = (b or {}).get("whatsapp_reminder") or {}
            is_ready = (b or {}).get("status") == "Products Ready"
            is_unack = str(n["notif_id"]).startswith("NTF-UNACK-")
            if is_unack:
                kind = "bill_call_unacknowledged"
                action_label = "Follow Up"
            elif is_ready:
                kind = "bill_call_placed"
                action_label = "View Call Status"
            else:
                kind = "bill_review"
                action_label = "Rewrite & Trigger Call"
            items.append({
                "kind": kind,
                "id": n["notif_id"],
                "bill_id": n["bill_id"],
                "farmer_id": n["farmer_id"],
                "farmer_name": fmeta.get("name") or n["farmer_id"],
                "assigned_agronomist": n["assigned_agronomist"],
                "title": n["title"],
                "message": n["message"],
                "action_label": action_label,
                "whatsapp_reminder": rem,
                "created_at": n["created_at"],
            })
        # Include assigned open escalations from Connect
        if self.connect_base:
            try:
                actionable = self._connect_req("GET", "/api/cases?queue=actionable")
                for c in (actionable if isinstance(actionable, list) else []):
                    st = c.get("call_state") or ""
                    if st not in ("S11", "S12", "S05", "S07", "S08", "S10"):
                        continue
                    fid = str(c.get("farmer_id") or "")
                    fmeta = farmers_by_id.get(fid) or {}
                    owner = str(c.get("assigned_owner") or fmeta.get("agronomist") or "").strip()
                    if r == "agronomist" and owner != a:
                        continue
                    items.append({
                        "kind": "escalation",
                        "id": f"ESC-{c['case_id']}",
                        "case_id": c["case_id"],
                        "farmer_id": fid,
                        "farmer_name": c.get("farmer_name") or fmeta.get("name") or fid,
                        "assigned_agronomist": owner,
                        "title": f"Escalation · {c.get('call_state_display') or st}",
                        "message": c.get("escalation_reason") or "Assigned case needs attention",
                        "created_at": c.get("updated_at") or c.get("created_at") or "",
                    })
            except ConnectApiError:
                pass
        items.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
        return {"unread_count": len(items), "items": items}

    def ack_agronomist_notification(self, notif_id: str, *, role: str = "", actor: str = "") -> dict:
        r = str(role or "").strip().lower()
        if r == "fpo":
            raise PermissionError("FPO cannot acknowledge agronomist notifications")
        return self.bills.acknowledge_notification(notif_id, agronomist=str(actor or "").strip() if r == "agronomist" else "")
