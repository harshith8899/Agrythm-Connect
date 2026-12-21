"""Calls placed by hand for a Trust AI farmer (one from the farmer tables) from the Farmer Directory's Call button:
the weather call, the visit acknowledgement call and the advisory (prescription) call."""
import json
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime
from http.server import ThreadingHTTPServer

import pytest

from test_farm_data_reader import fixture_db
from test_visit_calls import Dial, FakeTrustAI, context
from weathercall.server import make_handler
from weathercall.service import IST, DBFarmers, DashboardService
from weathercall.visits import VisitCalls


def trust(**over):
    return FakeTrustAI(context(farmer_id="D1", name="Farmer D1", cycle_id="C-D1", visit_id="V-D1", prescription_id="RX-D1",
                               prescription_status="approved", prescription_text="Demo product, 2 g/l, spray.", **over))


@pytest.fixture
def api(tmp_path):
    farm_target = fixture_db(tmp_path)
    s = DashboardService(str(tmp_path / "dash.db"), env={"GATE0_WEATHER": "mock", "GATE0_TELEPHONY": "mock"},
                         now=lambda: datetime(2026, 12, 4, 11, 0, tzinfo=IST))   # inside calling hours (05:00 to 22:00)
    dial, ta = Dial(), trust()
    v = VisitCalls(s, env={"TRUST_AI_WEBHOOK_SECRET": "x"}, dialler=dial, trust_ai=ta, background=False)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(s, {"*"}, token="DASH", require_auth=True, visits=v,
                                                             farm_target=farm_target))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def call(method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(base + path, data=data, method=method,
                                     headers={"X-API-Token": "DASH", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
    yield call, s, dial, ta
    srv.shutdown()
    srv.server_close()


def test_the_chooser_offers_the_visit_and_advisory_calls_with_what_they_are_about(api):
    call, *_ = api
    code, opts = call("GET", "/api/farmers/D1/call-options")
    assert code == 200
    assert opts["visit_acknowledgement"] == {"why": "", "detail": "Visit on 2026-12-03 by Chetan Dabke", "done_at": ""}
    assert opts["prescription"] == {"why": "", "detail": "Advisory version 2 (approved)", "done_at": ""}
    assert opts["trust_ai_calls_live"] is False                              # the test dialler places no real calls
    assert call("GET", "/api/farmers/NOPE/call-options")[0] == 400            # unknown farmer (GET answers 400)


def test_a_visit_call_by_hand_is_placed_and_a_done_one_only_again_when_confirmed(api):
    call, _, dial, ta = api
    code, res = call("POST", "/api/farmers/D1/trust-ai-call", {"call_type": "visit_acknowledgement"})
    assert code == 202 and res["event_id"].startswith("AC-") and len(dial.placed) == 1
    assert ta.outcomes[-1]["call_type"] == "visit_acknowledgement" and ta.outcomes[-1]["outcome"] == "Completed"
    assert call("GET", "/api/farmers/D1/call-options")[1]["visit_acknowledgement"]["done_at"]
    code, res = call("POST", "/api/farmers/D1/trust-ai-call", {"call_type": "visit_acknowledgement"})
    assert code == 400 and "already done" in res["error"] and len(dial.placed) == 1        # not again without a yes
    code, _ = call("POST", "/api/farmers/D1/trust-ai-call", {"call_type": "visit_acknowledgement", "again": True})
    assert code == 202 and len(dial.placed) == 2


def test_the_advisory_call_reads_the_approved_prescription_and_is_refused_when_not_approved(api, tmp_path):
    call, _, dial, ta = api
    assert call("POST", "/api/farmers/D1/trust-ai-call", {"call_type": "prescription"})[0] == 202
    assert dial.placed[-1][2]["prescription_text"] == "Demo product, 2 g/l, spray."
    from weathercall import db
    from weathercall.adapters import farm_data as fd
    fd.upsert(db.connect(str(tmp_path / "farm.db")), "advisories", {"advisory_id": "RX-D1", "status": "draft"})
    code, res = call("POST", "/api/farmers/D1/trust-ai-call", {"call_type": "prescription", "again": True})
    assert code == 400 and res["error"] == "The advisory is not approved yet"


def test_a_weather_call_by_hand_works_like_any_other_but_the_daily_run_never_calls_them(api):
    call, s, *_ = api
    code, res = call("POST", "/api/farmers/F1/call", {"mode": "retry"})
    assert code == 202 and res["started"] is True
    for _ in range(50):                                   # the call runs in the background
        if s.db.execute("SELECT status FROM dash_results WHERE farmer_id='F1'").fetchone():
            break
        time.sleep(0.1)
    assert s.db.execute("SELECT status FROM dash_results WHERE farmer_id='F1'").fetchone() is not None
    assert s.db.execute("SELECT source FROM dash_farmers WHERE farmer_id='F1'").fetchone()[0] == "trust_ai"
    assert "F1" not in [f["farmer_id"] for f in s.farmers()]                         # the directory shows the Trust AI card
    assert "F1" not in DBFarmers(s.db, s.lock).list_callable_ids(date(2026, 12, 4))  # never in the daily run
    rows = call("GET", "/api/farmers")[1]
    assert [(r["farmer_id"], r.get("source", "")) for r in rows] == [("D1", "Trust AI"), ("F1", "Trust AI")]


def test_a_trust_ai_copy_never_replaces_an_own_farmer(tmp_path):
    s = DashboardService(str(tmp_path / "d.db"), env={"GATE0_WEATHER": "mock"})
    s.add_farmer({"farmer_id": "F9", "farmer_name": "Own", "phone_number": "9000000009", "preferred_language": "Hindi",
                  "village": "Halbarga", "district": "Bidar", "call_consent": "Yes", "active": "Yes"})
    from weathercall.contracts import FarmerContext, Language
    s.keep_trust_ai_farmer(FarmerContext("F9", "Other", Language.KN, "X", 1.0, 2.0, True, True, phone="9000000001"), "X", "Y", "Z")
    assert [f["farmer_name"] for f in s.farmers()] == ["Own"]


# ---- demo (test) farmers are always simulated, real farmers get real calls (4 Dec 2026) ------------------------------
@pytest.mark.parametrize("scenario, outcome", [("completed", "Completed"), ("no_answer", "Unresolved"),
                                               ("farmer_issue", "Human Escalation"), ("callback", "Follow-up Required")])
def test_a_demo_farmers_visit_call_is_simulated_with_its_test_result(tmp_path, scenario, outcome):
    from datetime import timedelta
    from test_visit_calls import T0, Clock, make
    dial, clock = Dial(), Clock()
    ta = FakeTrustAI(context(phone="", is_demo=True, call_scenario=scenario))
    v = make(tmp_path, dial=dial, trust=ta, now=clock)
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    # no answer: the Gate 0 retries run; "call me at 5 PM": called back at 17:00, then (17:00 passed) next morning
    for at in (T0 + timedelta(minutes=30), T0 + timedelta(minutes=90), T0.replace(hour=17, minute=0),
               (T0 + timedelta(days=1)).replace(hour=9, minute=0)):
        clock.at = at
        v.run_due_retries()
    assert dial.placed == []                                    # the real dialler is never used
    assert ta.outcomes[-1]["outcome"] == outcome and v.calls()[0]["note"] == "simulated (demo farmer)"


def test_a_demo_farmers_weather_call_is_simulated_and_the_placeholder_never_dialled(api):
    call, s, *_ = api
    real = []

    class Real:
        mode, live = "real", True

        def place(self, phone, language_name, variables):
            real.append(phone)
            raise AssertionError("a real call was placed")

        def outputs(self, attempt_id):
            return {}
    s.dialler = Real()
    from weathercall import db
    from weathercall.adapters import farm_data as fd
    code, _ = call("POST", "/api/farmers/D1/call", {"mode": "retry"})             # D1 is a demo farmer in the tables
    assert code == 202
    for _ in range(50):
        if s.db.execute("SELECT status FROM dash_results WHERE farmer_id='D1'").fetchone():
            break
        time.sleep(0.1)
    assert real == [] and s.db.execute("SELECT source, phone FROM dash_farmers WHERE farmer_id='D1'").fetchone() == \
        ("trust_ai_demo", "0000000000")
    assert s._send_message("D1", date(2026, 12, 4), "weather", {}).startswith("not sent: demo farmer")
    # even if the copy lost its mark, the placeholder number is refused rather than dialled
    s.db.execute("UPDATE dash_farmers SET source='trust_ai' WHERE farmer_id='D1'")
    from weathercall.contracts import FarmerContext, Language
    res, _ = s._place(FarmerContext("D1", "x", Language.KN, "x", 1.0, 1.0, True, True, phone="0000000000"), None)
    assert res.error == "placeholder number of a demo farmer" and real == []


def test_visit_and_advisory_calls_show_in_call_logs_with_their_outcome(api):
    call, _, _, ta = api
    ta.ctx = {**ta.ctx, "phone": "9876543210"}
    assert call("POST", "/api/farmers/D1/trust-ai-call", {"call_type": "visit_acknowledgement"})[0] == 202
    rows = call("GET", "/api/calls")[1]
    visit = next(r for r in rows if r.get("call_type") == "Observation call")
    assert visit["farmer_name"] == "Farmer D1" and visit["status"] == "Completed" and visit["outcome"] == "Completed"
    assert visit["disposition"].startswith("Completed: ") and visit["phone_number"] == "******0002"
    assert "9876543210" not in json.dumps(rows) and "9000000002" not in json.dumps(rows)
    assert call("GET", f"/api/calls/{visit['call_id']}")[1]["call_type"] == "Observation call"


def test_trust_ai_farmers_are_known_to_the_incoming_line_but_never_in_the_daily_run(api):
    """They get our observation and advisory calls, so they ring back (20 Dec 2026)."""
    call, s, *_ = api
    class Line:
        inbound_ready, live, mode, sent = True, False, "x", []

        def push_inbound_many(self, entries, name):
            self.sent += entries
    s.dialler = Line()
    s._refresh_inbound(force=True)
    assert {"F1"} <= {e["fid"] for e in Line.sent} and all(e["variables"]["farmer_name"] for e in Line.sent)
    assert "F1" not in s._make_ports().farmers.list_callable_ids(date(2026, 12, 4))
    assert "F1" not in [f["farmer_id"] for f in s.farmers()]
    s.db.execute("INSERT INTO dash_farmers(farmer_id,name,phone,language,consent,active,source) VALUES('GONE','Gone','9000000009','kn',1,1,'trust_ai')")
    s.db.commit()
    s._refresh_inbound(force=True)
    assert s.db.execute("SELECT active FROM dash_farmers WHERE farmer_id='GONE'").fetchone()[0] == 0     # deleted in Trust AI
