"""Mock Trust AI on Agrythm Connect's farmer tables (ACK-105): demo farmers seeded into the tables, add and edit a farmer,
visit done -> signed event -> visit acknowledgement call, advisory draft -> approve -> call, team test phones only.

Run: python -m pytest -q mock-trust-ai/tests   (all data made up; every phone number here is fake)
"""
import hashlib
import hmac
import io
import json
import sys
import urllib.error
from datetime import datetime
from pathlib import Path

import pytest

HERE_T = Path(__file__).resolve()
BACKEND_T = HERE_T.parents[2] / "gate0" / "backend"
sys.path[:0] = [str(BACKEND_T / "trust_ai_demo"), str(BACKEND_T)]
from mock_trust_ai import HERE, IST, MockTrustAI, clean_phone, sign  # noqa: E402
from weathercall import db  # noqa: E402
from weathercall.adapters import farm_data  # noqa: E402

T0 = datetime(2026, 12, 2, 11, 0, tzinfo=IST)
TEAM = "9000000001,9000000002"
ENV = {"CONNECT_EVENTS_URL": "http://connect/api/trust-ai/events", "TRUST_AI_WEBHOOK_SECRET": "s3", "TRUST_AI_TOKEN": "tok",
       "TEAM_TEST_PHONES": TEAM}


class Opener:
    def __init__(self, code=None):
        self.requests, self.code = [], code

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        if self.code:
            raise urllib.error.HTTPError(req.full_url, self.code, "x", {}, io.BytesIO(b""))
        r = io.BytesIO(b"{}")
        r.status = 202
        return r


class Geo(Opener):
    """Answers Open-Meteo geocoding with one Karnataka result; event posts as usual."""
    def __call__(self, req, timeout=None):
        if "geocoding" in req.full_url:
            self.requests.append(req)
            return io.BytesIO(json.dumps({"results": [{"latitude": 18.04351, "longitude": 77.20601, "admin2": "Bīdar District",
                                                       "admin3": "Bhalki"}]}).encode())
        return super().__call__(req, timeout)


def app(tmp_path, env=ENV, opener=None, **kw):
    return MockTrustAI(db_target=tmp_path / "connect.db", state_path=tmp_path / "state.json", env=env,
                       opener=opener or Opener(), now=lambda: T0, background=False, **kw)


# ---- the demo farmers live in Agrythm Connect's tables ----------------------------------------------------------------
def test_demo_farmers_are_added_once_and_stay_cleared(tmp_path):
    """Cleared demo farmers are not added back when the demo starts again (user, 17 Dec 2026)."""
    import sqlite3
    a = app(tmp_path)
    assert {"TA-F001", "TA-F002", "TA-F003"} <= set(a.farmers)
    a.close()
    con = sqlite3.connect(tmp_path / "connect.db")
    con.execute("DELETE FROM farmers")
    con.commit()
    con.close()
    b = app(tmp_path)
    assert b.farmers == []
    b.close()


def test_demo_data_file_has_no_phone_numbers_and_every_record_group():
    raw = (HERE / "demo_data.json").read_text(encoding="utf-8")
    assert '"phone"' not in raw
    for f in json.loads(raw)["farmers"]:
        for key in ("location", "land_record", "farm", "weather_setup", "crop_cycle", "basal_inputs", "seed_treatment",
                    "sprays", "irrigation", "team", "prescription"):
            assert key in f, (f["farmer_id"], key)


def test_demo_farmers_are_seeded_into_the_farmer_tables_as_demo(tmp_path):
    app(tmp_path)
    conn = db.connect(tmp_path / "connect.db")
    rows = conn.execute("SELECT farmer_id, is_demo FROM farmers ORDER BY farmer_id").fetchall()
    assert rows == [("TA-F001", 1), ("TA-F002", 1), ("TA-F003", 1)]
    for table in ("farms", "crop_cycles", "advisories"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 3, table
    kinds = {r[0] for r in conn.execute("SELECT kind FROM crop_inputs WHERE cycle_id='TA-C001'")}
    assert {"basal", "spray", "irrigation"} <= kinds
    assert farm_data.callable_farmer_ids(conn) == []          # a real calling run never sees a demo farmer


def test_the_screens_read_the_tables_and_edits_survive_a_restart(tmp_path):
    a = app(tmp_path)
    f = a.farmer("TA-F001")
    assert f["crop_cycle"]["crop"] == "Chilli" and f["farm"]["lat"] == pytest.approx(14.6778)
    assert f["basal_inputs"] and f["sprays"] and f["irrigation"]["method"] == "Drip" and f["seed_treatment"]["done"]
    assert f["prescription"]["status"] == "approved" and f["prescription"]["items"][0]["product"]
    a.update_farmer("TA-F001", {"crop_cycles.crop": "Turmeric"})
    assert app(tmp_path).farmer("TA-F001")["crop_cycle"]["crop"] == "Turmeric"   # the seed never overwrites an edit


def test_an_old_state_file_is_imported_once(tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({
        "phones": {"TA-F001": "9000000001", "TA-F002": "9123456789"},
        "visits": [{"visit_id": "V-OLD", "farmer_id": "TA-F001", "cycle_id": "TA-C001", "agronomist": "Chetan Dabke",
                    "observations": "old visit", "completed_at": "2026-12-01T10:00:00+05:30"}],
        "events": [{"event_id": "EV-OLD", "type": "visit_completed", "farmer_id": "TA-F001", "occurred_at": "2026-12-01T10:00:00+05:30",
                    "delivery": "delivered"}],
        "outcomes": [{"event_id": "EV-OLD", "farmer_id": "TA-F001", "outcome": "Completed"}]}), encoding="utf-8")
    a = app(tmp_path)
    f = a.farmer("TA-F001")
    assert f["phone"] == "" and [v["visit_id"] for v in f["visits"]] == ["V-OLD"]   # demo farmers get no phone
    assert [e["event_id"] for e in f["events"]] == ["EV-OLD"] and f["outcomes"][0]["outcome"] == "Completed"
    assert a.farmer("TA-F002")["phone"] == ""
    assert not (tmp_path / "state.json").exists() and (tmp_path / "state.json.imported").exists()


# ---- demo farmers are simulated, added farmers are real (4 Dec 2026) ----------------------------------------------------
def test_demo_farmers_never_get_a_phone_and_carry_their_test_result(tmp_path):
    a = app(tmp_path)
    with pytest.raises(ValueError, match="simulated"):
        a.set_phone("TA-F001", "9000000001")
    results = {fid: a.context(fid)["farmer"] for fid in ("TA-F001", "TA-F002", "TA-F003")}
    assert {fid: (c["phone"], c["is_demo"], c["call_scenario"]) for fid, c in results.items()} == {
        "TA-F001": ("", True, "completed"), "TA-F002": ("", True, "no_answer"), "TA-F003": ("", True, "farmer_issue")}
    assert a.farmer("TA-F002")["call_scenario"] == "no_answer"


def test_a_real_farmer_takes_any_indian_mobile_and_it_stays_masked(tmp_path):
    a = app(tmp_path, opener=Geo())
    fid = a.add_farmer("Real Farmer", "Bhalki", "Bidar", consent=True)["farmer_id"]
    assert a.set_phone(fid, "+91 98765 43210")["phone"] == "9876543210"
    assert a.farmer(fid)["phone"] == "9876543210" and "9876543210" not in json.dumps(a.summaries())
    c = a.context(fid)["farmer"]
    assert c["phone"] == "9876543210" and c["is_demo"] is False and c["call_scenario"] == ""   # only Connect's context
    for bad in ("12345", "5876543210"):
        with pytest.raises(ValueError):
            a.set_phone(fid, bad)
    assert a.set_phone(fid, "")["phone"] == ""
    assert clean_phone("09876543210") == "9876543210"


def test_a_farmer_added_before_this_change_becomes_a_real_farmer(tmp_path):
    a = app(tmp_path, opener=Geo())
    fid = a.add_farmer("Earlier Farmer", "Bhalki", "Bidar", "9876543210", consent=True)["farmer_id"]
    conn = db.connect(tmp_path / "connect.db")
    conn.execute("UPDATE farmers SET is_demo=1 WHERE farmer_id=?", (fid,))
    conn.execute("UPDATE farmers SET phone='9000000001' WHERE farmer_id='TA-F001'")
    conn.commit()
    app(tmp_path, opener=Geo())                                   # the next start fixes both
    assert conn.execute("SELECT is_demo FROM farmers WHERE farmer_id=?", (fid,)).fetchone()[0] == 0
    assert conn.execute("SELECT phone FROM farmers WHERE farmer_id='TA-F001'").fetchone()[0] == ""


# ---- add, edit and remove a farmer ------------------------------------------------------------------------------------
def test_a_farmer_added_in_the_form_is_stored_in_the_tables_with_their_own_place(tmp_path):
    a = app(tmp_path, opener=Geo())
    r = a.add_farmer("Demo Tester", "Bhalki", "Bidar", "+91 98765 43210", "hi", consent=True)
    assert r["farmer_id"] == "TA-F004"
    f = a.farmer("TA-F004")
    assert f["added"] and f["language"] == "hi" and f["consent"] and f["location"]["village"] == "Bhalki"
    assert (f["farm"]["lat"], f["farm"]["lon"]) == (18.0435, 77.206) and f["crop_cycle"]["cycle_id"] == "TA-C004"
    assert f["basal_inputs"] and f["phone"] == "9876543210"
    assert f["prescription"]["prescription_id"] == "RX-004" and f["prescription"]["status"] == "draft"   # must be approved first
    assert f["scenario"] is None                              # the first demo farmer's scenario is not theirs
    conn = db.connect(tmp_path / "connect.db")
    assert conn.execute("SELECT is_demo FROM farmers WHERE farmer_id='TA-F004'").fetchone()[0] == 0   # a real farmer
    for bad in [("", "Bhalki"), ("Ravi 9876543210", "Bhalki"), ("Ravi", "")]:
        with pytest.raises(ValueError):
            a.add_farmer(*bad)
    with pytest.raises(ValueError, match="Indian mobile"):
        a.add_farmer("Ravi", "Bhalki", phone="1234567890")


def test_edit_changes_what_the_call_uses_and_refuses_bad_values(tmp_path):
    a = app(tmp_path)
    a.update_farmer("TA-F001", {"farmers.language": "te", "farmers.agronomist": "Asha Rao", "farms.area_acres": "3",
                                "crop_cycles.crop": "Turmeric"})
    c = a.context("TA-F001")
    assert c["farmer"]["language"] == "te" and c["team"]["agronomist"] == "Asha Rao"
    with pytest.raises(ValueError):                 # no consent box: farmers are added only after they agreed (MoM 13 Dec)
        a.update_farmer("TA-F001", {"farmers.consent": False})
    assert c["crop_cycle"]["crop"] == "Turmeric" and a.farmer("TA-F001")["farm"]["area_acres"] == 3
    fields = {x["path"]: x for x in a.farmer("TA-F001")["edit_fields"]}
    assert fields["crop_cycles.crop"]["value"] == "Turmeric" and fields["farmers.name"]["label"]
    for bad in ({"farmers.language": "xx"}, {"farms.area_acres": "lots"}, {"crop_cycles.actual_planting_date": "3/12/26"},
                {"crop_cycles.stage": "call 9876543210"}, {"farmers.name": ""}, {"farms.lat": "200"}, {"farmers.phone": "1"}):
        with pytest.raises(ValueError):
            a.update_farmer("TA-F001", bad)
    with pytest.raises(KeyError):
        a.update_farmer("nope", {"farmers.village": "x"})


def test_a_removed_farmer_id_is_never_reused_and_a_demo_farmer_can_go_too(tmp_path):
    a = app(tmp_path, opener=Geo())
    fid = a.add_farmer("One", "Bhalki", "Bidar", "", "kn")["farmer_id"]
    a.complete_visit(fid)
    a.remove_farmer(fid)
    assert a.farmer(fid) is None
    assert a.add_farmer("Two", "Bhalki", "Bidar", "", "kn")["farmer_id"] != fid
    a.remove_farmer("TA-F001")                              # the user wants to clear the demo farmers too (18 Dec 2026)
    assert a.farmer("TA-F001") is None and app(tmp_path, opener=Geo()).farmer("TA-F001") is None    # not after a restart either
    with pytest.raises(KeyError):
        a.remove_farmer("TA-F001")


def test_the_admin_deletes_several_farmers_at_once(tmp_path):
    from server import route_post
    a = app(tmp_path, opener=Geo())
    ids = [a.add_farmer(n, "Bhalki", "Bidar", "", "kn")["farmer_id"] for n in ("One", "Two", "Three")]
    body = {"farmer_ids": [ids[0], ids[1], ids[1], "NOPE"]}
    assert route_post(a, "/api/farmers/remove", body, headers={"X-Mock-Role": "agronomist", "X-Mock-Actor": "Chetan Dabke"})[0] == 403
    assert route_post(a, "/api/farmers/remove", body, headers={"X-Mock-Role": "admin"}) == (200, {"removed": ids[:2], "count": 2})
    assert a.farmer(ids[2]) is not None and a.farmer(ids[0]) is None
    assert route_post(a, "/api/farmers/remove", {"farmer_ids": []}, headers={"X-Mock-Role": "admin"})[0] == 400


def test_deleting_a_farmer_cancels_their_waiting_calls_and_a_call_log_goes_through_connect(tmp_path, monkeypatch):
    a, asked = app(tmp_path, opener=Geo()), []
    a.connect_base = "http://connect.test"

    def connect(method, path, data=None, **_):
        asked.append((method, path, data))
        return {"call_ids": ["EV-9"]} if path == "/api/calls/deleted" else {"deleted": ["EV-9"], "kept": []}
    monkeypatch.setattr(a, "_connect_req", connect)
    a.remove_farmer("TA-F001")
    assert ("POST", "/api/farmers/TA-F001/cancel-waiting", {}) in asked
    a._exec("INSERT INTO mock_trust_ai_outcomes(event_id, farmer_id, at, data) VALUES('EV-9', 'TA-F002', '', ?)",
            (json.dumps({"event_id": "EV-9", "summary": "what was said"}),))
    assert a.delete_call_logs(["EV-9"], "admin")["deleted"] == ["EV-9"]
    assert a.farmer("TA-F002")["outcomes"] == []


# ---- visit done -> signed event ---------------------------------------------------------------------------------------
def test_a_completed_visit_is_stored_and_sends_one_signed_event(tmp_path):
    op = Opener()
    a = app(tmp_path, opener=op)
    out = a.complete_visit("TA-F001", "Chetan Dabke", "Leaves healthy")
    req = op.requests[0]
    assert req.full_url == ENV["CONNECT_EVENTS_URL"]
    assert req.headers["X-trustai-signature"] == "sha256=" + hmac.new(b"s3", req.data, hashlib.sha256).hexdigest()
    ev = json.loads(req.data)
    assert ev["type"] == "visit_completed" and ev["farmer_id"] == "TA-F001" and ev["cycle_id"] == "TA-C001"
    assert ev["visit_id"] == out["visit"]["visit_id"] and "phone" not in ev and "observations" not in ev
    conn = db.connect(tmp_path / "connect.db")
    row = conn.execute("SELECT status, observation, visited_by FROM visits WHERE visit_id=?", (ev["visit_id"],)).fetchone()
    assert row == ("done", "Leaves healthy", "Chetan Dabke")
    assert a.farmer("TA-F001")["events"][0]["delivery"] == "delivered"


def test_events_are_not_sent_unsigned_and_failures_are_recorded(tmp_path):
    a = app(tmp_path, env={"CONNECT_EVENTS_URL": "http://c/e", "TEAM_TEST_PHONES": TEAM})
    a.complete_visit("TA-F001")
    assert a.farmer("TA-F001")["events"][0]["delivery_note"] == "TRUST_AI_WEBHOOK_SECRET is not set"
    (tmp_path / "b").mkdir()
    b = app(tmp_path / "b", opener=Opener(code=401))
    ev = b.complete_visit("TA-F002")["event"]
    assert b.farmer("TA-F002")["events"][0]["delivery"] == "failed"
    assert b.resend(ev["event_id"])["delivery"] == "pending"


# ---- advisory: draft -> approve -> call -------------------------------------------------------------------------------
STEPS = [{"product": "Demo product", "dose": "2 g per litre", "method": "Spray on leaves", "timing": "Morning", "dose_tank": "30 g"}]


def test_an_advisory_is_only_sent_once_approved_and_an_edit_makes_it_a_new_draft(tmp_path):
    op = Opener()
    a = app(tmp_path, opener=op)
    rx = a.save_advisory("TA-F001", STEPS, "Clear the drain")
    assert rx["status"] == "draft" and rx["version"] == 2                     # the demo advisory was version 1, approved
    with pytest.raises(ValueError, match="approved"):
        a.send_advisory("TA-F001")
    rx = a.approve_advisory("TA-F001", "Chetan Dabke")
    assert rx["status"] == "approved" and rx["approved_by"] == "Chetan Dabke" and rx["approved_on"] == "2026-12-02"
    a.send_advisory("TA-F001")
    ev = json.loads(op.requests[-1].data)
    assert ev["type"] == "prescription_approved" and ev["prescription_id"] == "RX-001"
    assert a.context("TA-F001")["prescription"]["items"] == STEPS
    assert a.save_advisory("TA-F001", STEPS, "Clear the drain")["status"] == "approved"     # unchanged: stays approved
    for bad in ([], [{"product": ""}], [{"product": "call 9876543210"}]):
        with pytest.raises(ValueError):
            a.save_advisory("TA-F001", bad, "")


def test_the_product_table_is_kept_as_typed_with_the_tank_dose_worked_out(tmp_path):
    a = app(tmp_path)
    rx = a.save_advisory("TA-F001", [
        {"technical": "Mancozeb 75% WP", "product": "Demo Shield", "dose": "2.5 g per litre", "dose_tank": "99 g", "same_tank": True},
        {"technical": "Silicone wetter", "product": "", "dose": "100 ml per barrel", "dose_tank": "8 ml", "same_tank": True},
        {"product": "", "dose": ""}], "")
    assert rx["items"] == [
        {"product": "Demo Shield", "dose": "2.5 g per litre", "method": "", "timing": "", "technical": "Mancozeb 75% WP", "dose_tank": "37.5 g"},
        {"product": "Silicone wetter", "dose": "100 ml per barrel", "method": "", "timing": "", "dose_tank": "8 ml", "same_tank": True}]
    with pytest.raises(ValueError, match="product 2 has no name"):          # not dropped without a word
        a.save_advisory("TA-F001", [{"product": "Demo Shield", "dose": "2 g"}, {"dose": "3 g per litre"}], "")


def test_a_product_with_no_dose_is_not_approved(tmp_path):
    op = Opener()
    a = app(tmp_path, opener=op)
    a.save_advisory("TA-F001", [{"product": "Demo Shield", "dose": "2 g per litre"}, {"product": "Demo Wet", "dose": " "}], "")
    with pytest.raises(ValueError, match="dose is empty for Demo Wet"):
        a.approve_advisory("TA-F001", "Demo Agronomist")
    assert a.farmer("TA-F001")["prescription"]["status"] == "draft" and not op.requests


def test_an_advisory_saved_before_the_tank_dose_stays_approved(tmp_path):
    a = app(tmp_path)
    items = [{"product": "Demo Shield", "dose": "2 g per litre", "method": "", "timing": ""}]
    rx = a.save_advisory("TA-F001", items, "")
    a._upsert("advisories", {"advisory_id": rx["prescription_id"], "items": json.dumps(items), "status": "approved"})
    assert a.save_advisory("TA-F001", items, "")["status"] == "approved"


def test_the_demo_advisory_is_approved_and_carried_in_context(tmp_path):
    op = Opener()
    a = app(tmp_path, opener=op)
    a.send_advisory("TA-F002")
    ev = json.loads(op.requests[0].data)
    assert ev["prescription_id"] == "RX-002" and ev["cycle_id"] == "TA-C002"
    rx = a.context("TA-F002")["prescription"]
    assert rx["status"] == "approved" and rx["items"][0]["product"].startswith("Thiamethoxam")
    assert a.farmer("TA-F002")["scenario"]["title"]


# ---- Agrythm Connect's side ---------------------------------------------------------------------------------------------
def test_connect_needs_the_token_and_outcomes_refuse_phone_numbers(tmp_path):
    a = app(tmp_path)
    assert a.authorized("Bearer tok") and not a.authorized("Bearer nope") and not a.authorized("")
    assert app(tmp_path, env={}).authorized("")
    with pytest.raises(ValueError):
        a.record_outcome({"farmer_id": "TA-F001", "event_id": "EV-1", "summary": "call me on 9876543210"})
    a.record_outcome({"farmer_id": "TA-F001", "event_id": "EV-1", "outcome": "Completed", "summary": "ok"})
    a.record_outcome({"farmer_id": "TA-F001", "event_id": "EV-1", "outcome": "Follow-up Required", "summary": "later"})
    assert [o["outcome"] for o in a.farmer("TA-F001")["outcomes"]] == ["Follow-up Required"]   # one per event


def test_context_has_what_the_visit_call_needs(tmp_path):
    a = app(tmp_path)
    a.complete_visit("TA-F003", "Chetan Dabke")
    c = a.context("TA-F003")
    assert c["crop_cycle"]["cycle_id"] == "TA-C003" and c["team"]["agronomist"] and c["location"]["village"]
    assert c["last_visit"]["farmer_id"] == "TA-F003" and a.context("nope") is None


def test_signature_matches_connects_check():
    from weathercall.visits import verify_signature
    assert verify_signature("s3", b"{}", sign("s3", b"{}"))


def test_a_farmer_added_in_the_form_gets_the_visit_acknowledgement_call(tmp_path):
    """The ACK-105 done-when, end to end: add a farmer in the form, mark the visit done, Agrythm Connect places the call."""
    from weathercall.adapters.trust_ai_http import to_context
    from weathercall.contracts import AttemptStatus, ProviderCallResult
    from weathercall.service import DashboardService
    from weathercall.visits import COMPLETED, VisitCalls

    class Dial:
        def __init__(self):
            self.calls = []

        def place(self, phone, language_name, variables):
            self.calls.append((phone, language_name, variables["call_type"], variables["farmer_name"]))
            return ProviderCallResult(AttemptStatus.ANSWERED, "call-1", 40)

        def outputs(self, attempt_id):
            return {"acknowledged": "yes", "call_summary": "Farmer heard about the visit."}

    holder = {}

    class ToConnect(Geo):                         # the mock's event POST goes straight into Agrythm Connect's handler
        def __call__(self, req, timeout=None):
            if req.full_url == ENV["CONNECT_EVENTS_URL"]:
                code, _ = holder["visits"].handle_event(req.data, req.headers["X-trustai-signature"])
                r = io.BytesIO(b"{}")
                r.status = code
                return r
            return super().__call__(req, timeout)

    a = app(tmp_path, opener=ToConnect())

    class TrustAI:                                # Agrythm Connect reading the mock, as TrustAIHttp does over HTTP
        def context(self, fid):
            return to_context(a.context(fid))

        def post_outcome(self, outcome):
            a.record_outcome(outcome)

    dial = Dial()
    service = DashboardService(str(tmp_path / "connect.db"), env={"GATE0_TELEPHONY": "mock"}, now=lambda: T0)   # in calling hours
    holder["visits"] = VisitCalls(service, env={"TRUST_AI_WEBHOOK_SECRET": "s3", "GATE0_VISIT_CALL_DELAY_HOURS": "0"}, dialler=dial, trust_ai=TrustAI(),
                                  background=False)
    fid = a.add_farmer("Demo Tester", "Bhalki", "Bidar", "9000000002", "kn", consent=True)["farmer_id"]
    a.complete_visit(fid, "Chetan Dabke", "Leaf spots near the drain")
    assert dial.calls == [("9000000002", "Kannada", "visit_acknowledgement", "Demo Tester")]
    assert a.farmer(fid)["outcomes"][0]["outcome"] == COMPLETED


def test_a_browser_that_leaves_before_the_answer_is_not_an_error():
    """WinError 10053 in the demo terminal: the page closed the request while the weather was still being looked up."""
    import server as mock_server

    class Gone:
        def write(self, data):
            raise ConnectionAbortedError(10053, "aborted")

    handler_cls = mock_server.make_handler(type("App", (), {})())
    h = object.__new__(handler_cls)
    h.wfile, h.request_version, h.requestline, h.command = Gone(), "HTTP/1.1", "GET / HTTP/1.1", "GET"
    h._headers_buffer = []
    h._send(200, {"ok": True})                          # no exception
    assert h.close_connection is True


def test_mock_trust_ai_displays_and_acts_on_connect_cases(tmp_path):
    """Case State & Actions moved to Mock Trust AI: fetch farmer cases and resolve/close S12 -> S13 -> S14."""
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer
    import server as mock_server
    from weathercall.adapters.trust_ai_http import to_context
    from weathercall.server import make_handler as connect_handler
    from weathercall.service import DashboardService
    from weathercall.visits import VisitCalls

    class EscDial:
        mode, live = "mock", False

        def place(self, phone, language_name, variables):
            from weathercall.contracts import AttemptStatus, ProviderCallResult
            return ProviderCallResult(AttemptStatus.ANSWERED, provider_call_id="ATT-MOCK-1", duration_s=12)

        def outputs(self, cid):
            return {
                "acknowledged": "no",
                "farmer_issue": "Can I mix Neem oil with Mancozeb?",
                "callback_time": "",
                "call_summary": "Farmer asked about tank mixing.",
                "transcript": [],
            }

    service = DashboardService(str(tmp_path / "connect.db"), env={"GATE0_TELEPHONY": "mock"})
    connect_srv = ThreadingHTTPServer(("127.0.0.1", 0), None)
    cport = connect_srv.server_address[1]
    mock_env = {
        "CONNECT_EVENTS_URL": f"http://127.0.0.1:{cport}/api/trust-ai/events",
        "CONNECT_BASE_URL": f"http://127.0.0.1:{cport}",
        "TRUST_AI_WEBHOOK_SECRET": "s3",
        "TRUST_AI_TOKEN": "tok",
    }
    a = MockTrustAI(db_target=tmp_path / "connect.db", state_path=tmp_path / "state.json", env=mock_env, background=False)

    class TrustAI:
        def context(self, fid):
            return to_context(a.context(fid))

        def post_outcome(self, outcome):
            a.record_outcome(outcome)

    visits = VisitCalls(service, env={"TRUST_AI_WEBHOOK_SECRET": "s3", "GATE0_VISIT_CALL_DELAY_HOURS": "0"}, dialler=EscDial(), trust_ai=TrustAI(), background=False)
    connect_srv.RequestHandlerClass = connect_handler(service, {"*"}, token="DASH", require_auth=True, visits=visits)
    threading.Thread(target=connect_srv.serve_forever, daemon=True).start()

    mock_srv = ThreadingHTTPServer(("127.0.0.1", 0), mock_server.make_handler(a))
    threading.Thread(target=mock_srv.serve_forever, daemon=True).start()
    mbase = f"http://127.0.0.1:{mock_srv.server_address[1]}"

    def mreq(method, path, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(mbase + path, data=data, method=method, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode())

    try:
        a.complete_visit("TA-F003", "Vikram Kulkarni", "Leaf spot check")
        res = mreq("GET", "/api/farmers/TA-F003/cases")
        assert res["available"] is True and len(res["cases"]) >= 1
        c = res["cases"][0]
        cid = c["case_id"]
        assert c["call_state"] == "S12"
        assert c["assigned_owner"] == "Vikram Kulkarni"

        assigned = mreq("POST", "/api/connect/farmers/TA-F003/assign", {
            "owner": "Basavaraj K",
            "reason": "Single farmer-level assignment",
        })
        assert assigned["owner"] == "Basavaraj K" and assigned["updated_count"] >= 1
        reassigned = mreq("POST", "/api/connect/farmers/TA-F003/assign", {
            "owner": "Vikram Kulkarni",
            "reason": "Assign back for resolution",
        })
        assert reassigned["owner"] == "Vikram Kulkarni"

        assert res["default_owner"] == "Vikram Kulkarni"
        resolved = mreq("POST", f"/api/connect/cases/{cid}/resolve", {
            "resolution_note": "Advised farmer separately.",
            "expected_version": next(x["version"] for x in reassigned["cases"] if x["case_id"] == cid),
        })
        assert resolved["call_state"] == "S13"

        closed = mreq("POST", f"/api/connect/cases/{cid}/close", {
            "verified": True,
            "verification_note": "Confirmed complete.",
            "expected_version": resolved["version"],
        })
        assert closed["call_state"] == "S14"
    finally:
        mock_srv.shutdown()
        connect_srv.shutdown()


# ---- ACK-118: the FPO -------------------------------------------------------------------------------------------------
def test_approving_tells_the_fpo_and_sends_the_advisory_once(tmp_path):
    op = Opener()
    a = app(tmp_path, opener=op)
    a.save_advisory("TA-F001", STEPS, "")                                     # a new draft (the demo one was approved)
    rx = a.approve_advisory("TA-F001", "Chetan Dabke")
    assert rx["event"]["type"] == "prescription_approved" and len(op.requests) == 1
    orders = a.fpo_orders()
    assert [o["prescription_id"] for o in orders] == ["RX-001"] and orders[0]["status"] == "new"
    assert orders[0]["farmer"] and orders[0]["items"] == STEPS
    a.approve_advisory("TA-F001", "Chetan Dabke")                             # approved again: nothing more is sent
    assert len(op.requests) == 1 and len(a.fpo_orders()) == 1


def test_products_ready_sends_the_bill_to_agrythm_connect(tmp_path):
    op = Opener()
    a = app(tmp_path, opener=op)
    a.save_advisory("TA-F001", STEPS, "")
    a.approve_advisory("TA-F001", "Chetan Dabke")
    out = a.fpo_ready("RX-001", "₹1,250", "delivery", "2026-12-03")
    ev = json.loads(op.requests[-1].data)
    assert ev["type"] == "bill_ready" and ev["prescription_id"] == "RX-001" and ev["bill_amount"] == "1250"
    assert ev["fulfilment"] == "delivery" and ev["ready_on"] == "2026-12-03" and ev["cycle_id"] == "TA-C001"
    assert out["order"]["status"] == "ready" and a.fpo_orders()[0]["bill_amount"] == "1250"
    for bad in ("", "abc", "0", "-5"):
        with pytest.raises(ValueError):
            a.fpo_ready("RX-001", bad)
    with pytest.raises(KeyError):
        a.fpo_ready("RX-NOPE", "100")


def test_the_dashboard_script_parses(tmp_path):
    """A JavaScript syntax error blanks the whole mock page (found 8 Dec). Checked with node when it is installed."""
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    html = (BACKEND_T.parent / "frontend" / "public" / "mock-trust-ai.html").read_text(encoding="utf-8")
    js = tmp_path / "page.js"
    start = html.index("<script>") + 8
    end = html.index("</script>", start)
    js.write_text(html[start:end], encoding="utf-8")
    r = subprocess.run([node, "--check", str(js)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[:500]


# ---- two kinds of advisory (CEO, MoM 13 Dec 2026) ------------------------------------------------------------------------
def test_a_custom_advisory_is_advice_only_and_never_goes_to_the_fpo(tmp_path):
    op = Opener()
    a = app(tmp_path, opener=op)
    with pytest.raises(ValueError):
        a.save_advisory("TA-F001", [], "", kind="custom")                     # the advice itself is needed
    rx = a.save_advisory("TA-F001", STEPS, "5 ದಿನದೊಳಗೆ ಕೊಯ್ಲು ಮಾಡಿ.", kind="custom")
    assert rx["kind"] == "custom" and rx["items"] == [] and rx["notes"] == "5 ದಿನದೊಳಗೆ ಕೊಯ್ಲು ಮಾಡಿ."
    out = a.approve_advisory("TA-F001", "Chetan Dabke", fpo_available=True, fpo_operator="Hanumanth")
    assert out["event"]["type"] == "prescription_approved" and len(op.requests) == 1
    assert a.fpo_orders() == []                                               # nothing for the FPO to prepare
    ctx = a.context("TA-F001")
    assert ctx["prescription"]["kind"] == "custom"


def test_a_product_advisory_still_needs_a_product(tmp_path):
    a = app(tmp_path)
    with pytest.raises(ValueError):
        a.save_advisory("TA-F001", [], "only words", kind="product")
    assert a.save_advisory("TA-F001", STEPS, "")["kind"] == "product"


def test_each_fpo_has_an_email_for_its_bill_reminders(tmp_path):
    """T+1 rule (MoM 13 Dec 2026): the FPO gets reminder emails, so Trust AI gives Connect the FPO's email."""
    a = app(tmp_path)
    op = a.context("TA-F001")["team"]["fpo_operator"]
    assert a.context("TA-F001")["team"]["fpo_email"] == ""
    with pytest.raises(ValueError):
        a.set_fpo_email(op, "not-an-email")
    a.set_fpo_email(op, "fpo@example.com")
    assert a.context("TA-F001")["team"]["fpo_email"] == "fpo@example.com"


def test_cases_from_before_a_farmer_was_added_are_not_theirs(tmp_path):
    """Needs follow-up showed cases of 7 and 13 Dec under farmers added on the 18th: the ids had been used before."""
    a = app(tmp_path)
    fid = a.add_farmer("Roopa", "Hokrana B")["farmer_id"]
    added = a._one("SELECT created_at FROM farmers WHERE farmer_id=?", (fid,))["created_at"][:10]
    old, new = {"case_id": "OLD", "created_at": "2020-01-01T10:00:00+05:30"}, {"case_id": "NEW", "created_at": f"{added}T23:00:00+05:30"}
    assert [c["case_id"] for c in a._own_cases(fid, [old, new])] == ["NEW"]


def test_an_id_agrythm_connect_still_knows_is_never_given_again(tmp_path):
    a = app(tmp_path)
    a._exec("CREATE TABLE IF NOT EXISTS visit_calls(event_id TEXT, farmer_id TEXT)")
    nxt = a.add_farmer("First", "Hokrana B")["farmer_id"]
    after = f"TA-F{int(nxt[-3:]) + 1:03d}"
    a._exec("INSERT INTO visit_calls(event_id, farmer_id) VALUES('EV-OLD', ?)", (after,))
    assert a.add_farmer("Second", "Hokrana B")["farmer_id"] != after


def test_approving_again_after_the_switch_sends_the_advisory_again(tmp_path):
    """What was only told in a simulated call can be sent for real (user, 20 Dec 2026); twice in one mode is still one."""
    class Switch:
        real = False

        def status(self):
            return {"real": self.real}
    a = app(tmp_path)
    a.demo_mode, fid = Switch(), a.summaries()[0]["farmer_id"]
    sent = lambda: [e for e in a._logged("mock_trust_ai_events", fid) if e["type"] == "prescription_approved"]
    a.save_advisory(fid, [], "ಸದ್ಯಕ್ಕೆ ನೀರು ಕಡಿಮೆ ಕೊಡಿ.", kind="custom")
    a.approve_advisory(fid, approved_by="Kavya Hegde")
    a.approve_advisory(fid, approved_by="Kavya Hegde")
    assert len(sent()) == 1
    Switch.real = True
    a.approve_advisory(fid, approved_by="Kavya Hegde")
    a.approve_advisory(fid, approved_by="Kavya Hegde")
    assert len(sent()) == 2
    a.close()


# ---- the farmer hears the approved words exactly (user, 20 Dec 2026) --------------------------------------------------
EN_ADVICE, KN_ADVICE = "1. Water less.\n2. Harvest within 5 days.", "1. ನೀರು ಕಡಿಮೆ ಕೊಡಿ.\n2. 5 ದಿನದೊಳಗೆ ಕೊಯ್ಲು ಮಾಡಿ."


def test_advice_in_another_language_needs_a_translation_that_was_read(tmp_path):
    a = app(tmp_path)
    a.translate_fn = lambda text, language: KN_ADVICE
    a.save_advisory("TA-F001", [], EN_ADVICE, kind="custom")
    with pytest.raises(ValueError, match="English, but the farmer speaks Kannada"):
        a.approve_advisory("TA-F001", "Chetan Dabke")
    t = a.translate_advisory("TA-F001", EN_ADVICE)
    assert t == {"needed": True, "language": "Kannada", "spoken": KN_ADVICE}
    assert a.context("TA-F001")["prescription"]["status"] != "approved"                # translating approves nothing
    a.save_advisory("TA-F001", [], EN_ADVICE, kind="custom", spoken=KN_ADVICE)
    a.approve_advisory("TA-F001", "Chetan Dabke")
    rx = a.context("TA-F001")["prescription"]
    assert rx["notes"] == EN_ADVICE and rx["spoken"] == KN_ADVICE and rx["status"] == "approved"


def test_a_translation_with_another_number_is_not_approved(tmp_path):
    a = app(tmp_path)
    a.save_advisory("TA-F001", [], EN_ADVICE, kind="custom", spoken=KN_ADVICE.replace("5", "8"))
    with pytest.raises(ValueError, match="number"):
        a.approve_advisory("TA-F001", "Chetan Dabke")


def test_changed_advice_drops_the_old_translation_and_the_approval(tmp_path):
    a = app(tmp_path)
    a.save_advisory("TA-F001", [], EN_ADVICE, kind="custom", spoken=KN_ADVICE)
    a.approve_advisory("TA-F001", "Chetan Dabke")
    rx = a.save_advisory("TA-F001", [], EN_ADVICE + " Today.", kind="custom", spoken=KN_ADVICE)
    assert rx["spoken"] == "" and rx["status"] == "draft"
    rx = a.save_advisory("TA-F001", [], KN_ADVICE, kind="custom", one_way=True)
    assert rx["one_way"] is True and a.save_advisory("TA-F001", STEPS, "", kind="product")["one_way"] is False


def test_his_own_language_needs_no_translation(tmp_path):
    a = app(tmp_path)
    assert a.translate_advisory("TA-F001", KN_ADVICE)["needed"] is False
    a.save_advisory("TA-F001", [], KN_ADVICE, kind="custom")
    assert a.approve_advisory("TA-F001", "Chetan Dabke")["status"] == "approved"


def test_today_in_the_advice_is_pointed_out_before_approving(tmp_path):
    """Written on the 19th, read to the farmer on the 20th as "today" (20 Dec 2026). A warning: it can still be approved."""
    a = app(tmp_path)
    rx = a.save_advisory("TA-F001", [], "ಇಂದು ಮಾಡಿದ ವೀಕ್ಷಣೆ.", kind="custom")
    assert rx["day_words"] == ["ಇಂದು"] and a.approve_advisory("TA-F001", "Chetan Dabke")["status"] == "approved"
    assert a.save_advisory("TA-F001", [], "ಡಿಸೆಂಬರ್ 19ರ ವೀಕ್ಷಣೆ.", kind="custom")["day_words"] == []


def test_one_way_is_chosen_per_advisory_and_must_be_approved_again_when_changed(tmp_path):
    a = app(tmp_path)
    assert a.save_advisory("TA-F001", [], KN_ADVICE, kind="custom")["one_way"] is False       # two-way unless chosen
    a.approve_advisory("TA-F001", "Chetan Dabke")
    rx = a.save_advisory("TA-F001", [], KN_ADVICE, kind="custom", one_way=True)
    assert rx["one_way"] is True and rx["status"] == "draft"
    assert a.approve_advisory("TA-F001", "Chetan Dabke")["status"] == "approved"
    assert a.context("TA-F001")["prescription"]["one_way"] is True


def test_one_way_is_approved_whatever_the_script_says(tmp_path):
    a = app(tmp_path)
    a.save_advisory("TA-F001", [], "Mancozeb 75% WP, ನೀರಿಗೆ 2 ml per litre ಸಿಂಪಡಿಸಿ.", kind="custom", one_way=True)
    assert a.approve_advisory("TA-F001", "Chetan Dabke")["status"] == "approved"


def test_a_one_way_text_is_never_translated(tmp_path):
    a = app(tmp_path)
    a.translate_fn = lambda *x, **k: pytest.fail("a one-way text is played as typed")
    rx = a.save_advisory("TA-F001", [], EN_ADVICE, kind="custom", spoken=KN_ADVICE, one_way=True)
    assert rx["spoken"] == "" and a.translate_advisory("TA-F001", save=True)["needed"] is False
    assert a.approve_advisory("TA-F001", "Chetan Dabke")["status"] == "approved"
    assert a.context("TA-F001")["prescription"]["notes"] == EN_ADVICE


def test_an_advisory_with_a_blank_is_not_approved(tmp_path):
    a = app(tmp_path)
    a.save_advisory("TA-F001", [], KN_ADVICE + "\n[confirmed amount per barrel]", kind="custom")
    with pytest.raises(ValueError, match="not filled in yet: .confirmed amount per barrel"):
        a.approve_advisory("TA-F001", "Chetan Dabke")
    a.save_advisory("TA-F001", [{"product": "Neem oil", "dose": "XX ml per litre"}], "", kind="product")
    with pytest.raises(ValueError, match="XX"):
        a.approve_advisory("TA-F001", "Chetan Dabke")
    assert a.context("TA-F001")["prescription"]["status"] == "draft"


def test_a_telugu_one_way_is_approved(tmp_path):
    a = app(tmp_path)
    a.update_farmer("TA-F001", {"farmers.language": "te"})
    a.save_advisory("TA-F001", [], "నీరు తక్కువ ఇవ్వండి.", kind="custom", one_way=True)
    assert a.approve_advisory("TA-F001", "Chetan Dabke")["status"] == "approved"


def test_a_custom_advisory_with_a_dose_is_asked_about_later_unless_someone_unticks_it(tmp_path):
    """User, 23 Dec 2026: custom advisories may hold products too, so they get the "did you do it?" call as well."""
    a = app(tmp_path)
    save = lambda text, **kw: a.save_advisory("TA-F001", [], text, kind="custom", **kw)["follow_up"]      # noqa: E731
    assert save("Spray Demo Shield, 10 ml per litre.") is True and save("ಪ್ರತಿ ಲೀಟರ್ ನೀರಿಗೆ 10 ಮಿಲಿ ಹಾಕಿ.") is True
    assert save("Harvest within 5 days.") is False and save("Harvest within 5 days.", follow_up=True) is True
    assert save("Spray Demo Shield, 10 ml per litre.", one_way=True) is False
    assert save("Spray Demo Shield, 10 ml per litre.", follow_up=False) is False
    v = a.save_advisory("TA-F001", [], "Harvest now.", kind="custom", follow_up=False)["version"]
    assert a.save_advisory("TA-F001", [], "Harvest now.", kind="custom", follow_up=True)["version"] == v + 1       # a change: approve again
    assert a.save_advisory("TA-F001", STEPS, "", kind="product", follow_up=True)["follow_up"] is False
