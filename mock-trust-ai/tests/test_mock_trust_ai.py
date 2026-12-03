"""Mock Trust AI: demo data, visit -> signed event, context for Connect, outcomes back. Run: python -m pytest -q mock-trust-ai/tests"""
import hashlib
import hmac
import io
import json
import sys
import urllib.error
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mock_trust_ai import HERE, IST, MockTrustAI, clean_phone, mask_phone, sign  # noqa: E402

T0 = datetime(2026, 12, 2, 11, 0, tzinfo=IST)
ENV = {"CONNECT_EVENTS_URL": "http://connect/api/trust-ai/events", "TRUST_AI_WEBHOOK_SECRET": "s3", "TRUST_AI_TOKEN": "tok"}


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


def app(tmp_path, env=ENV, opener=None):
    return MockTrustAI(state_path=tmp_path / "state.json", env=env, opener=opener or Opener(), now=lambda: T0, background=False)


def test_demo_data_has_no_phone_numbers_and_every_record_group():
    raw = (HERE / "demo_data.json").read_text(encoding="utf-8")
    assert '"phone"' not in raw
    for f in json.loads(raw)["farmers"]:
        for key in ("location", "land_record", "farm", "weather_setup", "crop_cycle", "basal_inputs", "seed_treatment",
                    "sprays", "irrigation", "team"):
            assert key in f, (f["farmer_id"], key)


def test_a_completed_visit_sends_one_signed_event_to_connect(tmp_path):
    op = Opener()
    a = app(tmp_path, opener=op)
    out = a.complete_visit("TA-F001", "Chetan Dabke", "Leaves healthy")
    req = op.requests[0]
    body = req.data
    assert req.full_url == ENV["CONNECT_EVENTS_URL"]
    assert req.headers["X-trustai-signature"] == "sha256=" + hmac.new(b"s3", body, hashlib.sha256).hexdigest()
    ev = json.loads(body)
    assert ev["type"] == "visit_completed" and ev["farmer_id"] == "TA-F001" and ev["cycle_id"] == "TA-C001"
    assert ev["visit_id"] == out["visit"]["visit_id"] and "phone" not in ev and "observations" not in ev
    assert a.farmer("TA-F001")["events"][0]["delivery"] == "delivered"


def test_events_are_not_sent_unsigned_and_failures_are_recorded(tmp_path):
    a = app(tmp_path, env={"CONNECT_EVENTS_URL": "http://c/e"})
    a.complete_visit("TA-F001")
    assert a.farmer("TA-F001")["events"][0]["delivery_note"] == "TRUST_AI_WEBHOOK_SECRET is not set"
    (tmp_path / "b").mkdir()
    b = app(tmp_path / "b", opener=Opener(code=401))
    ev = b.complete_visit("TA-F002")["event"]
    assert b.farmer("TA-F002")["events"][0]["delivery"] == "failed"
    assert b.resend(ev["event_id"])["delivery"] == "pending"


def test_phones_are_kept_out_of_demo_data_and_masked_on_the_dashboard(tmp_path):
    a = app(tmp_path)
    assert a.set_phone("TA-F001", "+91 98765 43210")["phone_masked"] == "******3210"
    assert a.farmer("TA-F001")["phone_masked"] == "******3210"
    assert "9876543210" not in json.dumps(a.farmer("TA-F001")) and "9876543210" not in json.dumps(a.summaries())
    assert a.context("TA-F001")["farmer"]["phone"] == "9876543210"          # only Connect's context carries it
    assert app(tmp_path).state["phones"]["TA-F001"] == "9876543210"          # kept across restarts, in data/ (ignored)
    with pytest.raises(ValueError):
        a.set_phone("TA-F001", "12345")
    assert clean_phone("09876543210") == "9876543210" and mask_phone("") == ""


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
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "gate0" / "backend"))
    from weathercall.visits import verify_signature
    assert verify_signature("s3", b"{}", sign("s3", b"{}"))


class Geo(Opener):
    """Answers Open-Meteo geocoding with one Karnataka result; event posts as usual."""
    def __call__(self, req, timeout=None):
        if "geocoding" in req.full_url:
            self.requests.append(req)
            return io.BytesIO(json.dumps({"results": [{"latitude": 18.04351, "longitude": 77.20601, "admin2": "Bīdar District",
                                                       "admin3": "Bhalki"}]}).encode())
        return super().__call__(req, timeout)


def test_a_farmer_added_on_the_dashboard_gets_default_records_and_their_own_place(tmp_path):
    a = app(tmp_path, opener=Geo())
    r = a.add_farmer("Demo Tester", "Bhalki", "Bidar", "+91 90000 00002", "hi", consent=True)
    f = a.farmer(r["farmer_id"])
    assert r["farmer_id"] == "TA-F004" and f["added"] and f["language"] == "hi" and f["consent"]
    assert (f["farm"]["lat"], f["farm"]["lon"]) == (18.0435, 77.206) and f["location"]["village"] == "Bhalki"
    assert f["crop_cycle"]["cycle_id"] == "TA-C004" and f["prescription"]["prescription_id"] == "RX-004"
    assert f["basal_inputs"] and f["phone_masked"] == "******0002" and a.context("TA-F004")["farmer"]["phone"] == "9000000002"
    for bad in [("", "Bhalki"), ("Ravi 9876543210", "Bhalki"), ("Ravi", "")]:
        with pytest.raises(ValueError):
            a.add_farmer(*bad)


def test_a_removed_farmer_id_is_never_reused(tmp_path):
    a = app(tmp_path, opener=Geo())
    fid = a.add_farmer("One", "Bhalki", "Bidar", "", "kn")["farmer_id"]
    a.complete_visit(fid)
    a.remove_farmer(fid)
    assert a.add_farmer("Two", "Bhalki", "Bidar", "", "kn")["farmer_id"] != fid
    with pytest.raises(KeyError):
        a.remove_farmer("TA-F001")                       # demo farmers stay


def test_own_data_overrides_the_defaults_only_while_switched_on(tmp_path):
    a = app(tmp_path)
    a.set_own_data("TA-F001", True, {"crop_cycle.crop": "Turmeric", "team.agronomist": "Asha Rao", "farm.area_acres": "3",
                                     "language": "te", "not.a.field": "x"})
    c = a.context("TA-F001")
    assert c["crop_cycle"]["crop"] == "Turmeric" and c["team"]["agronomist"] == "Asha Rao" and c["farmer"]["language"] == "te"
    fields = {x["path"]: x for x in a.farmer("TA-F001")["own_data"]["fields"]}
    assert fields["crop_cycle.crop"]["default"] == "Ginger" and fields["crop_cycle.crop"]["value"] == "Turmeric"
    a.set_own_data("TA-F001", False)
    assert a.context("TA-F001")["crop_cycle"]["crop"] == "Ginger"
    a.set_own_data("TA-F001", True)                       # switched back on: the typed values are still there
    assert a.context("TA-F001")["crop_cycle"]["crop"] == "Turmeric"
    for bad in ({"language": "xx"}, {"farm.area_acres": "lots"}, {"crop_cycle.actual_planting_date": "3/12/26"},
                {"crop_cycle.stage": "call 9876543210"}):
        with pytest.raises(ValueError):
            a.set_own_data("TA-F001", True, bad)


def test_the_advisory_button_sends_a_signed_prescription_event_and_context_carries_the_prescription(tmp_path):
    op = Opener()
    a = app(tmp_path, opener=op)
    a.send_advisory("TA-F002")
    ev = json.loads(op.requests[0].data)
    assert ev["type"] == "prescription_approved" and ev["prescription_id"] == "RX-002" and ev["cycle_id"] == "TA-C002"
    rx = a.context("TA-F002")["prescription"]
    assert rx["status"] == "approved" and rx["items"][0]["product"].startswith("Metalaxyl")
    assert a.farmer("TA-F002")["scenario"]["title"]
