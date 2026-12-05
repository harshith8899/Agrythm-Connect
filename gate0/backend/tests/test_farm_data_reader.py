"""ACK-106: the farmer data reader, the one way Agrythm Connect gets farmers, farms, crop cycles, visits and advisories.

All data is made up; every phone number is fake.
"""
import json
import pathlib
import threading
import urllib.request
from datetime import date
from http.server import ThreadingHTTPServer

import pytest

from weathercall import db, ports as P
from weathercall.adapters import farm_data as fd
from weathercall.adapters.farm_data_reader import FarmDataReader
from weathercall.contracts import FarmerContext, FarmerProfile, Language
from weathercall.config import Settings
from weathercall.engine import Ports, run_morning
from weathercall.adapters.local import SQLiteLedger
from weathercall.adapters.mock import MockTelephony, MockVoice, MockWeather

DAY = date(2026, 12, 4)


def fixture_db(path) -> str:
    """Two farmers in the tables: one real (F1), one demo (D1), each with a farm, crop cycle, visit and advisory."""
    target = str(path / "farm.db")
    conn = db.connect(target)
    fd.ensure_schema(conn)
    for fid, demo, phone in (("F1", 0, "9000000001"), ("D1", 1, "9000000002")):
        fd.upsert(conn, "farmers", {"farmer_id": fid, "name": f"Farmer {fid}", "phone": phone, "language": "kn", "consent": 1,
                                    "active": 1, "is_demo": demo, "village": "Halbarga", "district": "Bidar",
                                    "state": "Karnataka", "agronomist": "Chetan Dabke"})
        fd.upsert(conn, "farms", {"farm_id": f"P-{fid}", "farmer_id": fid, "area_acres": 2.5, "lat": 18.0412, "lon": 77.2063})
        fd.upsert(conn, "crop_cycles", {"cycle_id": f"C-OLD-{fid}", "farm_id": f"P-{fid}", "farmer_id": fid, "crop": "Maize",
                                        "status": "closed"})
        fd.upsert(conn, "crop_cycles", {"cycle_id": f"C-{fid}", "farm_id": f"P-{fid}", "farmer_id": fid, "crop": "Ginger",
                                        "stage": "Rhizome development", "status": "active"})
        fd.upsert(conn, "visits", {"visit_id": f"V-{fid}", "farmer_id": fid, "cycle_id": f"C-{fid}", "visited_by": "Chetan Dabke",
                                   "observation": "Leaf spots", "status": "done", "done_at": "2026-12-03 11:20:00"})
        fd.upsert(conn, "advisories", {"advisory_id": f"RX-{fid}", "farmer_id": fid, "cycle_id": f"C-{fid}",
                                       "items": json.dumps([{"product": "Demo product", "dose": "2 g/l", "method": "Spray",
                                                             "timing": "Morning"}]), "status": "approved", "version": 2,
                                       "approved_by": "Chetan Dabke", "approved_on": "2026-12-03"})
    return target


def test_the_reader_fits_both_sockets(tmp_path):
    r = FarmDataReader(fixture_db(tmp_path))
    assert isinstance(r, P.FarmerDataReader) and isinstance(r, P.FarmerSource)


def test_a_full_profile_comes_back_with_the_active_crop_cycle(tmp_path):
    p = FarmDataReader(fixture_db(tmp_path)).get_profile("F1")
    assert isinstance(p, FarmerProfile) and p.farmer_id == "F1" and p.language is Language.KN and not p.is_demo
    assert p.farm.farm_id == "P-F1" and p.farm.latitude == pytest.approx(18.0412)
    assert p.crop_cycle.cycle_id == "C-F1" and p.crop_cycle.crop == "Ginger"        # never last season's maize
    assert p.last_visit.visit_id == "V-F1" and p.last_visit.observation == "Leaf spots"
    assert p.advisory.advisory_id == "RX-F1" and p.advisory.status == "approved" and p.advisory.version == 2
    assert p.advisory.items[0]["product"] == "Demo product"
    assert "9000000001" not in repr(p)                                               # the phone never prints


def test_demo_farmers_are_never_in_a_calling_run(tmp_path):
    r = FarmDataReader(fixture_db(tmp_path))
    assert r.list_callable_ids(DAY) == ["F1"]
    assert r.list_farmer_ids() == ["F1"] and r.list_farmer_ids(include_demo=True) == ["D1", "F1"]
    assert r.get_context("D1") is None                      # not even by asking for it directly
    assert FarmDataReader(fixture_db(tmp_path), include_demo=True).get_context("D1") is not None   # demo tools only


def test_get_context_gives_the_engine_what_a_call_needs(tmp_path):
    c = FarmDataReader(fixture_db(tmp_path)).get_context("F1")
    assert isinstance(c, FarmerContext) and c.phone == "9000000001" and c.place_name == "Halbarga"
    assert (round(c.latitude, 4), round(c.longitude, 4)) == (18.0412, 77.2063) and c.consent and c.active
    assert FarmDataReader(fixture_db(tmp_path)).get_context("nobody") is None


def test_a_read_failure_never_raises_and_says_why_without_farmer_data(tmp_path):
    bad = tmp_path / "not-a-db.db"
    bad.write_bytes(b"this is not a database")
    r = FarmDataReader(str(bad))
    assert r.list_callable_ids(DAY) == [] and r.get_context("F1") is None and r.get_profile("F1") is None
    assert r.summaries() == []
    assert r.last_error and "F1" not in r.last_error


def test_a_read_failure_does_not_stop_the_daily_run(tmp_path):
    bad = tmp_path / "not-a-db.db"
    bad.write_bytes(b"this is not a database")
    ports = Ports(farmers=FarmDataReader(str(bad)), ledger=SQLiteLedger(), weather=MockWeather(), voice=MockVoice(),
                  telephony=MockTelephony())
    view = run_morning(DAY, ports, Settings())                             # returns normally, with nobody to call
    assert view.total == 0


def test_the_daily_run_calls_only_the_real_farmer(tmp_path):
    ports = Ports(farmers=FarmDataReader(fixture_db(tmp_path)), ledger=SQLiteLedger(), weather=MockWeather(), voice=MockVoice(),
                  telephony=MockTelephony())
    view = run_morning(DAY, ports, Settings())
    assert [r.farmer_id for r in view.rows] == ["F1"]


def test_summaries_for_the_dashboard_mask_the_phone(tmp_path):
    rows = FarmDataReader(fixture_db(tmp_path), include_demo=True).summaries()
    assert [r["farmer_id"] for r in rows] == ["D1", "F1"]
    d1 = rows[0]
    assert d1["is_demo"] and d1["phone"] == "******0002" and d1["crop"] == "Ginger" and d1["advisory_status"] == "approved"
    assert d1["last_visit"] == "2026-12-03 11:20:00" and "9000000002" not in json.dumps(rows)


def test_the_registry_can_choose_the_reader(tmp_path, monkeypatch):
    from weathercall.adapters import build_ports
    monkeypatch.setenv("GATE0_FARMERS", "farm_data")
    monkeypatch.setenv("GATE0_DB", fixture_db(tmp_path))
    monkeypatch.delenv("GATE0_DATABASE_URL", raising=False)
    assert isinstance(build_ports().farmers, FarmDataReader)


def test_only_the_reader_reads_the_farmer_tables():
    """Nothing else in Agrythm Connect may read farmers/farms/crop_cycles/visits/advisories directly (so switching the
    source to Trust AI changes only the reader). The table module itself and the reader are the only ones allowed."""
    import re
    root = pathlib.Path(__file__).parent.parent / "weathercall"
    allowed = {"farm_data.py", "farm_data_reader.py"}
    sql = re.compile(r"\b(FROM|JOIN|INTO|UPDATE)\s+(farmers|farms|crop_cycles|crop_inputs|visits|advisories)\b", re.I)
    for f in root.rglob("*.py"):
        if f.name in allowed:
            continue
        src = f.read_text(encoding="utf-8")
        assert not sql.search(src), (f.name, sql.search(src).group(0))
        assert "import farm_data\n" not in src and "farm_data as" not in src, f.name


def test_core_does_not_import_the_reader_or_the_database():
    root = pathlib.Path(__file__).parent.parent / "weathercall"
    for name in ("engine.py", "ports.py", "contracts.py", "script.py", "config.py"):
        src = (root / name).read_text(encoding="utf-8")
        assert "farm_data" not in src and "import db" not in src and "from .db" not in src and "sqlite3" not in src, name


def test_the_dashboard_lists_demo_farmers_over_http(tmp_path):
    from weathercall.server import make_handler
    from weathercall.service import DashboardService
    target = fixture_db(tmp_path)
    s = DashboardService(target, env={"GATE0_WEATHER": "mock"})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(s, {"*"}, token="DASH", require_auth=True))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        req = urllib.request.Request(base + "/api/farm-data/farmers", headers={"X-API-Token": "DASH"})
        with urllib.request.urlopen(req, timeout=5) as r:
            body = json.load(r)
        assert [x["farmer_id"] for x in body["farmers"]] == ["D1", "F1"] and body["error"] == ""
        assert "9000000001" not in json.dumps(body)
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(base + "/api/farm-data/farmers", timeout=5)          # no token, no data
    finally:
        srv.shutdown()
        srv.server_close()


def test_the_farmer_directory_shows_trust_ai_farmers_as_cards(tmp_path):
    """GET /api/farmers: the dashboard's own farmers, then the farmer tables' ones (also from a separate database) in the
    same row shape, marked source Trust AI, phone masked, none repeated."""
    from weathercall.server import make_handler
    from weathercall.service import DashboardService
    farm_target = fixture_db(tmp_path)
    s = DashboardService(str(tmp_path / "dash.db"), env={"GATE0_WEATHER": "mock"})
    s.add_farmer({"farmer_id": "F1", "farmer_name": "Own F1", "phone_number": "9000000009", "preferred_language": "Kannada",
                  "village": "Halbarga", "district": "Bidar", "state": "Karnataka", "call_consent": "Yes", "active": "Yes"})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(s, {"*"}, token="DASH", require_auth=True,
                                                             farm_target=farm_target))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        req = urllib.request.Request(base + "/api/farmers", headers={"X-API-Token": "DASH"})
        with urllib.request.urlopen(req, timeout=5) as r:
            rows = json.load(r)
        assert [(x["farmer_id"], x.get("source", "")) for x in rows] == [("F1", ""), ("D1", "Trust AI")]
        d1 = rows[1]
        assert d1["farmer_name"] == "Farmer D1" and d1["is_demo"] is True and d1["call_consent"] == "Yes"
        assert d1["preferred_language"] == "Kannada" and d1["state"] == "Karnataka" and d1["located"] is True
        assert set(d1) >= set(rows[0]) and "9000000002" not in json.dumps(rows)
    finally:
        srv.shutdown()
        srv.server_close()
