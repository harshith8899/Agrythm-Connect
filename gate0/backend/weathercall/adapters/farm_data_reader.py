"""The farmer data reader (ACK-106): the one way Agrythm Connect reads farmers, farms, crop cycles, visits and advisories.

Today it reads Agrythm Connect's own farmer tables (ACK-104, farm_data.py). When Trust AI connects, a reader for Trust AI
replaces this one behind the same port (ports.FarmerDataReader and ports.FarmerSource); nothing else changes, because
nothing else in Agrythm Connect reads those tables (a test checks that).

Rules
- Never raises. A read that fails gives an empty list or None, and last_error says why in plain words, with no farmer data,
  so a database problem can never stop the daily run.
- Demo farmers are left out unless include_demo is set, which only the demo tools and the dashboard's read-only list do.
  get_context (what a call uses) refuses a demo farmer the same way, so a real calling run can never dial one.
- Only the farmer's active crop cycle is used, never an old season's.
- The phone is in the profile and the call context only. Summaries for the dashboard mask it.
"""
from __future__ import annotations

import json
from datetime import date

from .. import db
from ..contracts import (AdvisoryRecord, CropCycleRecord, FarmerContext, FarmerProfile, FarmRecord, Language,
                         VisitRecord)
from . import farm_data

_LANG_LABELS = {"hi": "Hindi", "kn": "Kannada", "te": "Telugu", "en": "English"}


def _mask(phone: str) -> str:
    return ("******" + phone[-4:]) if phone else ""


def _safe(exc: Exception) -> str:
    """A reason fit for a log or the dashboard: never the query, the values or a farmer's details."""
    text = str(exc).lower()
    if "no such table" in text or "does not exist" in text:
        return "the farmer tables are not created yet"
    if "not a database" in text or "malformed" in text:
        return "the database file cannot be read"
    if "connect" in text or "timeout" in text:
        return "the database cannot be reached"
    return f"reading the farmer tables failed ({type(exc).__name__})"


class FarmDataReader:
    label = "Agrythm Connect farmer tables"

    def __init__(self, target: str, include_demo: bool = False):
        self.target, self.include_demo = str(target), include_demo
        self.last_error = ""

    def __repr__(self) -> str:                          # never shows a database address (it can hold a password)
        return f"FarmDataReader(include_demo={self.include_demo})"

    # -- database ------------------------------------------------------------------------------------------------------
    def _query(self, sql: str, params=()) -> list[dict]:
        postgres = db.is_postgres(self.target)
        conn = db.connect(self.target, check_same_thread=False)
        try:
            cur = conn.execute(sql, params)
            names = [d[0] for d in cur.description]
            return [dict(zip(names, r)) for r in cur.fetchall()]
        finally:
            if not postgres:                             # Postgres connections are shared per thread by db.connect
                conn.close()

    def _read(self, fn, empty):
        try:
            out = fn()
            self.last_error = ""
            return out
        except Exception as exc:                         # never raise: a failed read gives nothing, with a reason
            self.last_error = _safe(exc)
            return empty

    def prepare(self) -> None:
        """Creates any missing farmer table (the API does this when it starts). Never raises."""
        def go():
            conn = db.connect(self.target, check_same_thread=False)
            farm_data.ensure_schema(conn)
        self._read(go, None)

    # -- ports.FarmerDataReader ----------------------------------------------------------------------------------------
    def list_farmer_ids(self, include_demo: bool = False) -> list[str]:
        """Every farmer id (a read-only listing). Calls never come from here: they go through list_callable_ids."""
        where = "" if include_demo else " WHERE is_demo=0"
        return self._read(lambda: [r["farmer_id"] for r in self._query(f"SELECT farmer_id FROM farmers{where} ORDER BY farmer_id")], [])

    def get_profile(self, farmer_id: str) -> FarmerProfile | None:
        return self._read(lambda: self._profile(farmer_id), None)

    def _profile(self, fid: str) -> FarmerProfile | None:
        rows = self._query("SELECT * FROM farmers WHERE farmer_id=?", (fid,))
        if not rows:
            return None
        f = rows[0]
        farm = next(iter(self._query("SELECT * FROM farms WHERE farmer_id=? ORDER BY created_at, farm_id", (fid,))), None)
        cyc = next(iter(self._query("SELECT * FROM crop_cycles WHERE farmer_id=? AND status='active' "
                                    "ORDER BY updated_at DESC, cycle_id", (fid,))), None)
        visit = next(iter(self._query("SELECT * FROM visits WHERE farmer_id=? AND status='done' ORDER BY done_at DESC",
                                      (fid,))), None)
        rx = next(iter(self._query("SELECT * FROM advisories WHERE farmer_id=? AND cycle_id=? ORDER BY updated_at DESC",
                                   (fid, cyc["cycle_id"]))), None) if cyc else None
        try:
            language = Language(f["language"] or "en")
        except ValueError:
            language = Language.EN
        try:
            items = tuple(json.loads(rx["items"] or "[]")) if rx else ()
        except ValueError:
            items = ()
        return FarmerProfile(
            farmer_id=fid, display_name=f["name"] or "", language=language, village=f["village"] or "",
            district=f["district"] or "", state=f["state"] or "", consent=bool(f["consent"]), active=bool(f["active"]),
            is_demo=bool(f["is_demo"]), agronomist=f["agronomist"] or "", fpo_operator=f["fpo_operator"] or "",
            farm=FarmRecord(farm["farm_id"], farm["lat"], farm["lon"], farm["area_acres"], farm["land_type"] or "",
                            farm["soil_type"] or "", farm["weather_station_id"] or "") if farm else None,
            crop_cycle=CropCycleRecord(cyc["cycle_id"], cyc["crop"] or "", cyc["variety"] or "", cyc["season"] or "",
                                       cyc["stage"] or "", cyc["actual_planting_date"] or "") if cyc else None,
            last_visit=VisitRecord(visit["visit_id"], visit["visited_by"] or "", visit["done_at"] or "",
                                   visit["observation"] or "") if visit else None,
            advisory=AdvisoryRecord(rx["advisory_id"], rx["status"] or "draft", int(rx["version"] or 1), items,
                                    rx["notes"] or "", rx["approved_by"] or "", rx["approved_on"] or "") if rx else None,
            phone=f["phone"] or "")

    # -- ports.FarmerSource (the daily weather run) ---------------------------------------------------------------------
    def list_callable_ids(self, call_date: date) -> list[str]:
        """Consented, active, with a phone, and never a demo farmer (unless this reader is a demo tool's)."""
        demo = "" if self.include_demo else " AND is_demo=0"
        return self._read(lambda: [r["farmer_id"] for r in self._query(
            "SELECT farmer_id FROM farmers WHERE consent=1 AND active=1 AND phone IS NOT NULL AND phone<>''"
            f"{demo} ORDER BY farmer_id")], [])

    def get_context(self, farmer_id: str) -> FarmerContext | None:
        p = self.get_profile(farmer_id)
        if p is None or (p.is_demo and not self.include_demo):
            return None
        lat = p.farm.latitude if p.farm and p.farm.latitude is not None else 0.0
        lon = p.farm.longitude if p.farm and p.farm.longitude is not None else 0.0
        return FarmerContext(farmer_id=p.farmer_id, display_name=p.display_name, language=p.language,
                             place_name=p.village or p.district, latitude=float(lat), longitude=float(lon),
                             consent=p.consent, active=p.active, phone=p.phone)

    # -- the dashboard's read-only list -----------------------------------------------------------------------------------
    def summaries(self) -> list[dict]:
        """One short row per farmer for the dashboard. Phone masked; demo farmers only when include_demo is set."""
        def go():
            out = []
            ids = [r["farmer_id"] for r in self._query(
                "SELECT farmer_id FROM farmers" + ("" if self.include_demo else " WHERE is_demo=0") + " ORDER BY farmer_id")]
            for fid in ids:
                p = self._profile(fid)
                if p is None:
                    continue
                located = bool(p.farm and (p.farm.latitude or p.farm.longitude))
                out.append({"farmer_id": p.farmer_id, "name": p.display_name, "village": p.village, "district": p.district,
                            "state": p.state, "located": located,
                            "language": _LANG_LABELS.get(p.language.value, p.language.value), "is_demo": p.is_demo,
                            "consent": p.consent, "active": p.active, "phone": _mask(p.phone),
                            "crop": p.crop_cycle.crop if p.crop_cycle else "", "stage": p.crop_cycle.stage if p.crop_cycle else "",
                            "agronomist": p.agronomist,
                            "advisory_status": p.advisory.status if p.advisory else "",
                            "advisory_version": p.advisory.version if p.advisory else 0,
                            "last_visit": p.last_visit.done_at if p.last_visit else ""})
            return out
        return self._read(go, [])
