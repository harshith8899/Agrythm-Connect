"""The admin overview must not get slower with every farmer added (user, 19 Dec 2026): the database is far from the server,
so what counts is how many times it is asked."""
import json
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "gate0" / "backend" / "trust_ai_demo")]
from mock_trust_ai import ConnectApiError, MockTrustAI  # noqa: E402


def _app(tmp_path, connect=None):
    a = MockTrustAI(db_target=str(tmp_path / "t.db"), env={"CONNECT_BASE_URL": "http://connect.test"}, state_path=tmp_path / "none.json",
                    background=False)
    a._connect_req = connect or (lambda method, path, *x, **k: [])
    return a


def _queries(a) -> int:
    n, real = [], a._rows
    a._rows = lambda sql, params=(): n.append(sql) or real(sql, params)
    a.admin_overview(role="admin")
    a._rows = real
    return len(n)


def test_more_farmers_ask_the_database_no_more_often(tmp_path):
    a = _app(tmp_path, lambda method, path, *x, **k: [{"case_id": f"C{i}", "farmer_id": f, "created_at": "2999-01-01"}
                                                       for i, f in enumerate(a.farmers)] if path == "/api/cases" else [])
    few = _queries(a)
    for i in range(12):
        fid = f"X{i}"
        a._upsert("farmers", {"farmer_id": fid, "name": f"Test {fid}", "village": "V"})
    assert _queries(a) == few


def test_each_farmer_has_only_their_own_cases_from_after_they_were_added(tmp_path):
    cases = [{"case_id": "NEW", "farmer_id": "TA-F001", "created_at": "2999-01-01"},
             {"case_id": "OLD", "farmer_id": "TA-F001", "created_at": "2001-01-01"},
             {"case_id": "GONE", "farmer_id": "NOBODY", "created_at": "2999-01-01"}]
    got = _app(tmp_path, lambda m, path, *x, **k: cases if path == "/api/cases" else []).admin_overview(role="admin")["cases_by_farmer"]
    assert [c["case_id"] for c in got["TA-F001"]] == ["NEW"] and got["TA-F002"] == [] and "NOBODY" not in got


def test_connect_away_is_said_and_stops_nothing(tmp_path):
    def away(*x, **k):
        raise ConnectApiError(502, "away")
    out = _app(tmp_path, away).admin_overview(role="admin")
    assert len(out["farmers"]) == 3 and set(out["cases_by_farmer"].values()) == {None} and out["calls_today"] is None


def test_the_overview_leaves_the_bill_photos_in_the_database(tmp_path):
    a = _app(tmp_path)
    row = {c: "" for c in a.bills._BILL_COLS} | {"bill_id": "B1", "farmer_id": "TA-F001", "image_data_url": "data:image/png;base64,AAAA",
                                                "extracted_json": "{}", "approved_items_json": "[]", "review_reasons": "[]",
                                                "review_history": "[]", "status": "Rejected", "advisory_version": 1, "idempotency_key": "k",
                                                "total_cost": 5, "fulfilment_mode": "pickup", "ocr_available": 1, "version_changed": 0}
    a._exec(f"INSERT INTO fpo_bills({', '.join(row)}) VALUES({','.join('?' * len(row))})", tuple(row.values()))
    bill = a.admin_overview(role="admin")["bills"][0]
    assert bill["status"] == "Rejected" and "AAAA" not in json.dumps(bill)
    assert "AAAA" in json.dumps(a.farmer("TA-F001")["bills"])              # the farmer's own page still shows it
