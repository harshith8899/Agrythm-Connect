"""Call 01 of the advisory loop: a signed Trust AI 'visit_completed' event -> context check -> visit call -> outcome -> write-back."""
import io
import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer

import pytest

from weathercall.adapters.dialers import (MockVisitDialler, SarvamVisitDialler, VISIT_OUTPUT_VARS, make_visit_dialler)
from weathercall.adapters.mailer import RecordingMailer
from weathercall.adapters.trust_ai_http import TrustAIError, TrustAIHttp, make_trust_ai, to_context
from weathercall.contracts import AttemptStatus, ProviderCallResult
from weathercall.server import make_handler
from weathercall.service import DashboardService, IST
from weathercall.visits import (COMPLETED, ESCALATION, FOLLOW_UP, UNRESOLVED, VisitCalls, classify, sign, verify_signature)

A = AttemptStatus
T0 = datetime(2026, 12, 2, 11, 30, tzinfo=IST)
SECRET = "test-secret"


def context(**over):
    base = {"farmer_id": "TA-F001", "name": "Ravi Kumar Patil", "language": "kn", "phone": "9876543210", "consent": True,
            "active": True, "village": "Halbarga", "district": "Bidar", "cycle_id": "TA-C001", "crop": "Ginger", "variety": "Mahima",
            "stage": "Rhizome development", "agronomist": "Chetan Dabke", "fpo_operator": "Hanumanth", "context_version": "v1",
            "visit_id": "V-1", "visit_date": "2026-12-02",
            "observations": "Leaf spots on the lower leaves"}
    return {**base, **over}


class FakeTrustAI:
    def __init__(self, ctx=None, fail=None, fail_write=False):
        self.ctx, self.fail, self.fail_write, self.outcomes, self.asked = ctx or context(), fail, fail_write, [], []

    def context(self, farmer_id):
        self.asked.append(farmer_id)
        if self.fail:
            raise TrustAIError(self.fail)
        return self.ctx

    def post_outcome(self, outcome):
        if self.fail_write:
            raise TrustAIError("HTTP 503")
        self.outcomes.append(outcome)


class Dial:
    mode, live = "test", False

    def __init__(self, status=A.ANSWERED, out=None, boom=False):
        self.status, self.out, self.boom, self.placed = status, out, boom, []

    def place(self, phone, language_name, variables):
        if self.boom:
            raise ConnectionError("x")
        self.placed.append((phone, language_name, dict(variables)))
        return ProviderCallResult(self.status, provider_call_id="ATT-1", duration_s=41)

    def outputs(self, attempt_id):
        return self.out if self.out is not None else {"call_summary": "The farmer thanked us.", "acknowledged": "yes",
                                                      "farmer_issue": "", "callback_time": "", "transcript": [{"speaker": "Agent", "text": "hi"}]}


class Clock:
    def __init__(self, at=T0):
        self.at = at

    def __call__(self):
        return self.at


def make(tmp_path, dial=None, trust=None, env=None, now=None):
    s = DashboardService(str(tmp_path / "v.db"), env={"GATE0_WEATHER": "mock"}, now=now or (lambda: T0), mailer=RecordingMailer())
    v = VisitCalls(s, env={"TRUST_AI_WEBHOOK_SECRET": SECRET, "GATE0_VISIT_CALL_DELAY_HOURS": "0",
                                    "GATE0_ADVISORY_FPO_WAIT": "0", **(env or {})}, dialler=dial or Dial(),
                   trust_ai=trust if trust is not None else FakeTrustAI(), background=False)
    return v


def event(**over):
    ev = {"event_id": "EV-1", "type": "visit_completed", "occurred_at": "2026-12-02T11:29:00+05:30", "farmer_id": "TA-F001",
          "cycle_id": "TA-C001", "visit_id": "V-1", "agronomist_name": "Chetan Dabke", **over}
    body = json.dumps(ev).encode()
    return body, sign(SECRET, body)


# ---- the webhook ----------------------------------------------------------------------------------------------------
def test_signature_is_hmac_sha256_of_the_exact_body():
    body = b'{"a":1}'
    assert verify_signature(SECRET, body, sign(SECRET, body))
    assert not verify_signature(SECRET, body + b" ", sign(SECRET, body))
    assert not verify_signature("", body, sign("", body)) and not verify_signature(SECRET, body, "")


def test_events_are_refused_without_a_secret_or_with_a_bad_signature_or_shape(tmp_path):
    body, sig = event()
    s = DashboardService(str(tmp_path / "n.db"), env={"GATE0_WEATHER": "mock"}, now=lambda: T0, mailer=RecordingMailer())
    assert VisitCalls(s, env={}, dialler=Dial(), trust_ai=FakeTrustAI(), background=False).handle_event(body, sig)[0] == 503
    v = make(tmp_path)
    assert v.handle_event(body, sign("other", body))[0] == 401
    b2, s2 = event(type="harvest_done")      # a type nobody sends: refused
    assert v.handle_event(b2, s2)[0] == 422
    b3, s3 = event(cycle_id="")
    assert v.handle_event(b3, s3) == (400, {"error": "missing cycle_id"})
    assert v.calls() == []


def test_a_visit_event_calls_the_farmer_once_in_their_language_with_only_the_visit_facts(tmp_path):
    dial, trust = Dial(), FakeTrustAI()
    v = make(tmp_path, dial, trust)
    body, sig = event()
    assert v.handle_event(body, sig) == (202, {"status": "accepted", "event_id": "EV-1"})
    assert v.handle_event(body, sig) == (200, {"status": "duplicate", "event_id": "EV-1"})       # Trust AI may send twice
    opening = dial.placed[0][2].pop("_opening")                 # every call opens with who and why (agent v27, 13 Dec 2026)
    assert "Agrythm" in opening and "Chetan Dabke" in opening
    assert dial.placed == [("9876543210", "Kannada", {"farmer_name": "Ravi Kumar Patil", "agronomist_name": "Chetan Dabke",
                                                      "crop_name": "Ginger", "village_name": "Halbarga",
                                                      "call_type": "visit_acknowledgement",
                                                      "now_text": "Wednesday, 2 December 2026, 11:30 AM",
                                                      "prescription_text": ""})]
    row = v.calls()[0]
    assert row["status"] == "completed" and row["outcome"] == COMPLETED and row["acknowledged"] == "yes"
    assert row["next_action"].startswith("Advisory pending") and row["written_back"] == "sent" and row["duration_s"] == 41
    assert "9876543210" not in json.dumps(v.calls())


def test_the_outcome_is_written_back_to_trust_ai_without_a_phone_number(tmp_path):
    trust = FakeTrustAI()
    v = make(tmp_path, trust=trust)
    v.handle_event(*event())
    o = trust.outcomes[0]
    assert o["call_type"] == "visit_acknowledgement" and o["event_id"] == "EV-1" and o["cycle_id"] == "TA-C001"
    assert o["outcome"] == COMPLETED and o["call_id"] == "ATT-1" and "9876543210" not in json.dumps(o)


@pytest.mark.parametrize("ctx,reason", [
    (context(consent=False), "No call consent"),
    (context(active=False), "Farmer is inactive"),
    (context(cycle_id="TA-C999"), "crop cycle"),
    (context(phone="12345"), "not a 10-digit"),
    (context(farmer_id="TA-F002"), "different farmer"),
])
def test_no_call_when_the_context_does_not_allow_it_and_trust_ai_is_told_why(tmp_path, ctx, reason):
    dial, trust = Dial(), FakeTrustAI(ctx)
    v = make(tmp_path, dial, trust)
    v.handle_event(*event())
    row = v.calls()[0]
    assert dial.placed == [] and row["status"] == "skipped" and row["outcome"] == UNRESOLVED and reason in row["next_action"]
    assert trust.outcomes[0]["status"] == "skipped"


def test_trust_ai_unreachable_means_no_call_yet_and_a_check_again(tmp_path):
    dial = Dial()
    v = make(tmp_path, dial, FakeTrustAI(fail="HTTP 502"))
    v.handle_event(*event())
    row = v.calls()[0]                     # waits up to 4 hours, then a person (test_missing_data_wait.py)
    assert dial.placed == [] and row["status"] == "waiting" and "HTTP 502" in row["next_action"] and row["written_back"] in (None, "")


def test_in_test_mode_the_visit_call_goes_to_the_test_number(tmp_path):
    dial = Dial()
    v = make(tmp_path, dial, FakeTrustAI(context(phone="")), env={"GATE0_VISIT_TEST_PHONE": "+91 90000 00001"})
    v.handle_event(*event())
    assert dial.placed[0][0] == "9000000001" and v.calls()[0]["note"] == "test number"


def test_a_farmer_report_goes_to_a_person_and_a_missed_call_is_unresolved(tmp_path):
    v = make(tmp_path, Dial(out={"call_summary": "s", "acknowledged": "yes", "farmer_issue": "Yellow leaves near the drain",
                                  "callback_time": ""}))
    v.handle_event(*event())
    assert v.calls()[0]["outcome"] == ESCALATION and v.calls()[0]["farmer_issue"] == "Yellow leaves near the drain"
    (tmp_path / "b").mkdir()
    clock, dial, trust = Clock(), Dial(status=A.NO_ANSWER), FakeTrustAI()
    v2 = make(tmp_path / "b", dial, trust, now=clock)
    v2.handle_event(*event())                                      # attempt 1 at 11:30, then the Gate 0 retries
    clock.at = T0.replace(hour=12)
    v2.run_due_retries()
    clock.at = T0.replace(hour=13)
    v2.run_due_retries()
    row = v2.calls()[0]
    assert len(dial.placed) == 3 and row["outcome"] == UNRESOLVED and row["status"] == "no_answer" and row["attempts"] == 3
    assert len(trust.outcomes) == 1                               # Trust AI hears once, after the last attempt


def test_a_call_that_cannot_be_placed_or_written_back_is_recorded_not_lost(tmp_path):
    clock = Clock()
    v = make(tmp_path, Dial(boom=True), now=clock)
    v.handle_event(*event())
    assert v.calls()[0]["status"] == "retrying"                   # Gate 0: a failure is tried once more after 30 min
    clock.at = T0.replace(hour=12)
    v.run_due_retries()
    assert v.calls()[0]["status"] == "failed" and "ConnectionError" in v.calls()[0]["next_action"]
    (tmp_path / "w").mkdir()
    v2 = make(tmp_path / "w", Dial(), FakeTrustAI(fail_write=True))
    v2.handle_event(*event())
    assert v2.calls()[0]["outcome"] == COMPLETED and v2.calls()[0]["written_back"] == "failed: HTTP 503"


def test_classify_puts_every_call_in_one_of_four_outcomes():
    assert classify(A.ANSWERED, {"acknowledged": "yes"})[0] == COMPLETED
    assert classify(A.ANSWERED, {"acknowledged": "yes", "farmer_issue": "pests"})[0] == ESCALATION
    assert classify(A.ANSWERED, {"callback_time": "17:00"}) == (FOLLOW_UP, "Farmer asked to be called at 17:00")
    assert classify(A.ANSWERED, {"acknowledged": "no_response"})[0] == FOLLOW_UP
    assert classify(A.BUSY, {})[0] == classify(A.FAILED, {})[0] == UNRESOLVED


# ---- adapters -------------------------------------------------------------------------------------------------------
class Opener:
    def __init__(self, answer=None, code=None):
        self.requests, self.answer, self.code = [], answer, code

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        if self.code:
            raise urllib.error.HTTPError(req.full_url, self.code, "x", {}, io.BytesIO(b'{"phone":"9876543210"}'))
        return io.BytesIO(json.dumps(self.answer or {}).encode())


def test_trust_ai_http_reads_context_and_posts_outcomes_with_the_token():
    raw = {"farmer": {"farmer_id": "TA-F001", "name": "R", "language": "kn", "phone": "9876543210", "consent": True, "active": True},
           "location": {"village": "Halbarga"}, "crop_cycle": {"cycle_id": "TA-C001", "crop": "Ginger"}, "team": {"agronomist": "Chetan"}}
    op = Opener(raw)
    t = TrustAIHttp("http://mock:8090/", "TOK", opener=op)
    c = t.context("TA-F001")
    assert c["cycle_id"] == "TA-C001" and c["phone"] == "9876543210" and c["agronomist"] == "Chetan"
    assert op.requests[0].full_url == "http://mock:8090/api/v1/context/TA-F001"
    assert op.requests[0].headers["Authorization"] == "Bearer TOK"
    t.post_outcome({"event_id": "EV-1"})
    assert op.requests[1].full_url.endswith("/api/v1/outcomes") and op.requests[1].get_method() == "POST"
    with pytest.raises(TrustAIError) as e:
        TrustAIHttp("http://mock", opener=Opener(code=500)).context("x")
    assert e.value.safe_text == "HTTP 500" and "TOK" not in repr(t)
    assert to_context({})["consent"] is False and make_trust_ai({}) is None


def test_visit_calls_use_their_own_sarvam_agent_or_are_simulated():
    d, note = make_visit_dialler({})
    assert isinstance(d, MockVisitDialler) and "simulated" in note
    d, note = make_visit_dialler({"GATE0_TELEPHONY": "sarvam_agent"})
    assert isinstance(d, MockVisitDialler) and "SARVAM_VISIT_APP_ID" in note
    env = {"GATE0_TELEPHONY": "sarvam_agent", "SARVAM_ORG_ID": "o", "SARVAM_WORKSPACE_ID": "w", "SARVAM_APP_ID": "weather-app",
           "SARVAM_CONNECTION_ID": "c", "SARVAM_AGENT_PHONE": "+910000000000", "SARVAM_AGENT_API_KEY": "k",
           "SARVAM_VISIT_APP_ID": "visit-app", "SARVAM_VISIT_APP_VERSION": "3"}
    d, note = make_visit_dialler(env)
    assert isinstance(d, SarvamVisitDialler) and d.app == "visit-app" and d.app_version == 3 and note == ""
    assert d.output_vars == VISIT_OUTPUT_VARS and "acknowledged" in d.output_vars


# ---- over HTTP ------------------------------------------------------------------------------------------------------
def test_the_event_route_checks_the_signature_not_the_dashboard_token(tmp_path):
    s = DashboardService(str(tmp_path / "h.db"), env={"GATE0_WEATHER": "mock"}, now=lambda: T0, mailer=RecordingMailer())
    v = VisitCalls(s, env={"TRUST_AI_WEBHOOK_SECRET": SECRET, "GATE0_VISIT_CALL_DELAY_HOURS": "0"}, dialler=Dial(),
                   trust_ai=FakeTrustAI(), background=False)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(s, {"*"}, token="DASH", require_auth=True, visits=v))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def post(body, sig):
        req = urllib.request.Request(base + "/api/trust-ai/events", data=body, method="POST",
                                     headers={"Content-Type": "application/json", "X-TrustAI-Signature": sig})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code
    try:
        body, sig = event()
        assert post(body, "sha256=bad") == 401
        assert post(body, sig) == 202
        try:
            urllib.request.urlopen(base + "/api/visit-calls")
            assert False, "visit calls need the dashboard token"
        except urllib.error.HTTPError as e:
            assert e.code == 401
        req = urllib.request.Request(base + "/api/visit-calls", headers={"X-API-Token": "DASH"})
        with urllib.request.urlopen(req) as r:
            assert json.load(r)[0]["outcome"] == COMPLETED
    finally:
        srv.shutdown()


# ---- the prescription call -------------------------------------------------------------------------------------------
RX_ITEMS = [{"product": "Mancozeb 75% WP", "dose": "2.5 grams per litre of water", "method": "Spray on the leaves", "timing": "Within 2 days"},
            {"product": "Remove affected clumps", "dose": "-", "method": "Pull them out", "timing": "Before the spray"}]


def rx_context(**over):
    return context(**{"prescription_id": "RX-001", "prescription_status": "approved",
                      "prescription_text": "1. Mancozeb 75% WP; 2.5 grams per litre of water; Spray on the leaves; Within 2 days.", **over})


def rx_event(**over):
    return event(**{"event_id": "EV-RX", "type": "prescription_approved", "prescription_id": "RX-001", "visit_id": "", **over})


def test_prescription_text_is_numbered_exact_and_skips_empty_parts():
    from weathercall.visits import prescription_text
    assert prescription_text(RX_ITEMS, "Clear the drain.") == (
        "1. Mancozeb 75% WP; 2.5 grams per litre of water; 500 grams per 200 litre barrel; Spray on the leaves; Within 2 days. "
        "2. Remove affected clumps; Pull them out; Before the spray. Also: Clear the drain.")
    assert prescription_text([{"dose": "x"}], "") == ""


def test_an_approved_prescription_is_read_out_with_the_advisory_agent(tmp_path):
    dial, trust = Dial(), FakeTrustAI(rx_context())
    v = make(tmp_path, dial, trust)
    assert v.handle_event(*rx_event())[0] == 202
    variables = dial.placed[0][2]
    assert variables["call_type"] == "prescription" and variables["prescription_text"].startswith("1. Mancozeb 75% WP; 2.5 grams")
    row = v.calls()[0]
    assert row["event_type"] == "prescription_approved" and row["visit_id"] == "RX-001" and row["outcome"] == COMPLETED
    assert row["next_action"].startswith("Prescription understood") and trust.outcomes[0]["call_type"] == "prescription"


@pytest.mark.parametrize("ctx,reason", [
    (rx_context(prescription_status="draft"), "No approved prescription"),
    (rx_context(prescription_text=""), "No approved prescription"),
    (rx_context(prescription_id="RX-999"), "not the farmer's current one"),
])
def test_nothing_is_read_out_unless_that_prescription_is_approved(tmp_path, ctx, reason):
    dial = Dial()
    v = make(tmp_path, dial, FakeTrustAI(ctx))
    v.handle_event(*rx_event())
    status = "waiting" if reason.startswith("No approved") else "skipped"     # not approved yet may still come (7 Dec)
    assert dial.placed == [] and v.calls()[0]["status"] == status and reason in v.calls()[0]["next_action"]


def test_a_prescription_event_needs_its_prescription_id(tmp_path):
    v = make(tmp_path)
    assert v.handle_event(*rx_event(prescription_id="")) == (400, {"error": "missing prescription_id"})


def test_the_trust_ai_context_carries_the_prescription():
    c = to_context({"prescription": {"prescription_id": "RX-1", "status": "approved", "items": RX_ITEMS, "notes": "n"}})
    assert c["prescription_id"] == "RX-1" and c["prescription_status"] == "approved" and c["prescription_text"].endswith("Also: n")


# ---- ACK-74: every event type the ticket names is received; FPO events are stored, not called ----------------------
def test_the_same_event_sent_three_times_is_stored_once_and_calls_once(tmp_path):
    dial = Dial()
    v = make(tmp_path, dial)
    body, sig = event()
    answers = [v.handle_event(body, sig)[0] for _ in range(3)]
    assert answers == [202, 200, 200] and len(dial.placed) == 1 and len(v.calls()) == 1
    assert v.calls()[0]["source"] == "trust_ai" and v.calls()[0]["received_at"]


def test_advisory_approved_is_the_same_as_prescription_approved(tmp_path):
    v = make(tmp_path)
    body, sig = event(type="advisory_approved", prescription_id="RX-1")
    assert v.handle_event(body, sig)[0] == 202
    assert v.calls()[0]["event_type"] == "prescription_approved"


@pytest.mark.parametrize("etype", ["handover_confirmed"])   # bill_ready calls the farmer since ACK-118 (8 Dec)
def test_fpo_events_are_checked_stored_once_and_never_call(tmp_path, etype):
    dial = Dial()
    v = make(tmp_path, dial)
    body, sig = event(event_id="FPO-1", type=etype, cycle_id="")
    assert v.handle_event(body, sig) == (202, {"status": "stored", "event_id": "FPO-1"})
    assert v.handle_event(body, sig) == (200, {"status": "duplicate", "event_id": "FPO-1"})
    assert v.handle_event(body, "sha256=bad")[0] == 401
    rows = v.db.execute("SELECT event_id, event_type, farmer_id, source, received_at FROM fpo_events").fetchall()
    assert len(rows) == 1 and rows[0][:4] == ("FPO-1", etype, "TA-F001", "fpo") and rows[0][4]
    assert dial.placed == [] and v.calls() == []                # not a call: kept out of visit_calls and Call Logs


def test_a_call_cancelled_while_another_rings_is_not_dialled_afterwards(tmp_path):
    """14 Dec 2026: two retries due at once; the first rang for two minutes, the second was cancelled from the call
    details meanwhile, and was dialled anyway from the list taken before (it ended as 'failed')."""
    clock = Clock(T0)
    dial = Dial(status=A.NO_ANSWER)
    v = make(tmp_path, dial, FakeTrustAI(context(visit_id="")), now=clock)
    v.handle_event(*event())
    v.handle_event(*event(event_id="EV-2", visit_id="V-2", occurred_at="2026-12-01T11:00:00+05:30"))   # another visit
    assert len(dial.placed) == 2
    due = max(next_try(v, "EV-1"), next_try(v, "EV-2"))
    ringing = dial.place

    def place_and_cancel(*a):
        if len(dial.placed) == 2:                 # while the first retry rings, EV-2 is cancelled from the call details
            v.cancel("EV-2", "demo", "cancelled from the call details")
        return ringing(*a)
    dial.place = place_and_cancel
    clock.at = due
    v.run_due_retries()
    assert len(dial.placed) == 3                  # only the first retry was dialled
    r = next(c for c in v.calls() if c["event_id"] == "EV-2")
    assert r["status"] == "cancelled"


def next_try(v, event_id):
    return datetime.fromisoformat(next(c for c in v.calls() if c["event_id"] == event_id)["next_try_at"])


# ---- a server restart in the middle of a call (20 Dec 2026) -----------------------------------------------------------
class Restarted(Dial):
    """What Sarvam says about the call that was ringing when the server stopped."""
    found = None

    def find_placed(self, ref, since):
        self.asked = ref
        return self.found


def cut_off(tmp_path, dial, minutes):
    clock = Clock()
    v = make(tmp_path, dial, FakeTrustAI(context()), now=clock)
    v.db.execute("INSERT INTO visit_calls(event_id, received_at, event_type, farmer_id, cycle_id, visit_id, agronomist, status, "
                 "call_state, updated_at, occurred_at, attempts) VALUES('EV-X',?,'visit_completed','TA-F001','TA-C001','V-1','Chetan Dabke',"
                 "'calling','S02',?,?,1)", (T0.isoformat(),) * 3)
    v.db.commit()
    v.state_store.ensure_case("EV-X", source_table="visit_calls", farmer_id="TA-F001", call_date=T0.isoformat()[:10],
                              record_kind="visit_completed", initial_state="S02", reason="t")
    clock.at = T0 + timedelta(minutes=minutes)
    v.run_due_retries()
    return v


def test_a_call_cut_off_by_a_restart_is_finished_from_sarvams_record_and_not_rung_again(tmp_path):
    d = Restarted()
    d.found = ProviderCallResult(AttemptStatus.ANSWERED, provider_call_id="ATT-9", duration_s=75)
    v = cut_off(tmp_path, d, 11)
    row = v.calls()[0]
    assert d.asked == "EV-X" and d.placed == []
    assert row["status"] == "completed" and row["call_id"] == "ATT-9" and row["duration_s"] == 75


def test_a_call_still_on_the_phone_or_just_started_is_left_alone(tmp_path):
    d = Restarted()
    assert cut_off(tmp_path, d, 5).calls()[0]["status"] == "calling" and not hasattr(d, "asked")


def test_a_cut_off_call_sarvam_does_not_know_is_closed_so_the_farmer_can_be_called_again(tmp_path):
    d = Restarted()
    v = cut_off(tmp_path, d, 25)
    assert v.calls()[0]["status"] == "failed" and d.placed == []
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")      # no longer "in progress"
    assert len(d.placed) == 1
