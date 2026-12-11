"""Comprehensive automated test suite for ACK-76 14-state machine, governance, callbacks, stop-calls, reliability, and migration."""
import os
import json
import sqlite3
import threading
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from http.server import ThreadingHTTPServer

import pytest

from weathercall.adapters.dialers import MockDialler
from weathercall.adapters.mailer import RecordingMailer
from weathercall.call_states import (
    CallStateStore,
    callback_case_id,
    migrate_call_states,
)
from weathercall.contracts import (
    AttemptStatus,
    CALL_STATE_LABELS,
    CallOutcome,
    CallState,
    ProviderCallResult,
    parse_call_state,
)
from weathercall.migrate_db import TABLES
from weathercall.server import create_session_token, make_handler
from weathercall.service import DashboardService, IST, NETWORK_DROP
from weathercall.state_machine import (
    ALLOWED_TRANSITIONS,
    ConcurrencyConflictError,
    InvalidTransitionError,
    UnauthorizedTransitionError,
    is_transition_allowed,
    validate_transition,
)
from weathercall.visits import VisitCalls, sign

A = AttemptStatus
D = date(2026, 11, 5)
T0 = datetime(2026, 11, 5, 10, 0, tzinfo=IST)
HEAD = "Farmer ID,Farmer Name,Mobile Number,Village,District,State,Preferred Calling Language,Call Consent,Active\n"
ONE_CSV = HEAD + "F1,Ramesh,9876543210,Mandya,Mandya,Karnataka,Hindi,Yes,Yes\n"
SECRET = "test-secret"


class ScriptedDialler:
    mode, live = "scripted", False

    def __init__(self, statuses, *, outputs=None, errors=None):
        self.statuses = list(statuses)
        self.errors = list(errors or [])
        self.outputs_map = outputs or {}
        self.calls = []

    def place(self, phone, language_name, variables):
        idx = len(self.calls) + 1
        aid = f"ATT-{idx}"
        self.calls.append((aid, phone, language_name, dict(variables)))
        st = self.statuses.pop(0) if self.statuses else A.ANSWERED
        err = self.errors.pop(0) if self.errors else ""
        return ProviderCallResult(st, provider_call_id=aid, duration_s=45 if st == A.ANSWERED else 0, error=err)

    def outputs(self, attempt_id):
        if callable(self.outputs_map):
            return self.outputs_map(attempt_id)
        return self.outputs_map.get(
            attempt_id,
            {
                "call_summary": "Understood weather forecast.",
                "callback_time": "",
                "understood_weather": "yes",
                "stop_calls_requested": "no",
                "transcript": [{"speaker": "Agent", "text": "Namaskara"}],
            },
        )


class FakeFallbackSender:
    def __init__(self, *, should_succeed=True, channel="whatsapp", error="gateway down"):
        self.should_succeed = should_succeed
        self.channel = channel
        self.error = error
        self.sent = []

    def __call__(self, fid, day, kind, weather, callback_time=""):
        self.sent.append((fid, day.isoformat(), kind, callback_time))
        if self.should_succeed:
            return {"status": "sent", "channel": self.channel, "note": ""}
        return {"status": "failed", "channel": self.channel, "note": self.error}


class Clock:
    def __init__(self, now=T0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, **kw):
        self.now += timedelta(**kw)
        return self.now


class FakeTrustAI:
    def __init__(self, ctx=None):
        self.ctx = ctx or {
            "farmer_id": "TA-F001",
            "name": "Ravi Kumar",
            "language": "kn",
            "phone": "9876543210",
            "consent": True,
            "active": True,
            "village": "Halbarga",
            "district": "Bidar",
            "cycle_id": "TA-C001",
            "crop": "Ginger",
            "variety": "Mahima",
            "stage": "Vegetative",
            "agronomist": "agro_chetan",
            "fpo_operator": "fpo_hanu",
            "context_version": "v1",
            "observations": "Leaf spots on the lower leaves",   # ACK-79, 7 Dec: no observations, no acknowledgement call
        }
        self.outcomes = []

    def context(self, farmer_id):
        return self.ctx

    def post_outcome(self, outcome):
        self.outcomes.append(outcome)


def make_service(tmp_path, *, dialler=None, now=None, fallback_sender=None):
    return DashboardService(
        str(tmp_path / "ack76.db"),
        dialler=dialler or ScriptedDialler([A.ANSWERED]),
        env={"GATE0_WEATHER": "mock"},
        now=now or Clock(),
        mailer=RecordingMailer(),
        fallback_sender=fallback_sender,
    )


# ---------------------------------------------------------------------------
# 1. State-transition matrix tests (S01-S14, zero admin bypass)
# ---------------------------------------------------------------------------
def test_enum_defines_exact_14_states():
    expected = {
        "S01": "Scheduled",
        "S02": "Calling",
        "S03": "Connected",
        "S04": "Completed",
        "S05": "No Answer",
        "S06": "Retry Scheduled",
        "S07": "Network Interrupted",
        "S08": "Processing Failed",
        "S09": "Fallback Sent",
        "S10": "Clarification Required",
        "S11": "Human Escalation",
        "S12": "Awaiting Human",
        "S13": "Resolved",
        "S14": "Closed",
    }
    assert [s.value for s in CallState] == list(expected.keys())
    assert {s.value: s.label for s in CallState} == expected
    assert CALL_STATE_LABELS == expected
    for k, label in expected.items():
        assert parse_call_state(k) == CallState(k)
        assert parse_call_state(label) == CallState(k)


def test_transition_matrix_allows_only_configured_pairs_and_blocks_all_others(tmp_path):
    svc = make_service(tmp_path)
    store = svc.state_store
    allowed_count = 0
    rejected_count = 0

    for src in CallState:
        for dst in CallState:
            cid = f"CASE-{src.value}-{dst.value}"
            store.ensure_case(
                cid,
                farmer_id="F1",
                initial_state=src,
                assigned_owner="owner1",
                assigned_role="ops_manager",
            )
            if is_transition_allowed(src, dst):
                allowed_count += 1
                rule = ALLOWED_TRANSITIONS[src][dst]
                actor_id = "owner1" if (rule.requires_owner or "assigned_owner" in rule.allowed_roles) else "system"
                actor_role = "ops_manager" if rule.requires_owner else next(
                    (r for r in rule.allowed_roles if r != "assigned_owner"),
                    "ops_manager",
                )
                res = store.transition(
                    cid,
                    dst,
                    reason="valid test transition",
                    actor_id=actor_id,
                    actor_role=actor_role,
                    verified=True,
                )
                assert res.applied is True
                assert res.status == "accepted"
                assert store.get_case(cid)["call_state"] == dst.value
            else:
                rejected_count += 1
                assert not is_transition_allowed(src, dst)
                with pytest.raises(InvalidTransitionError):
                    store.transition(
                        cid,
                        dst,
                        reason="admin override attempt",
                        actor_id="owner1",
                        actor_role="admin",
                        verified=True,
                    )
                case = store.get_case(cid)
                assert case["call_state"] == src.value
                assert case["history"][-1]["record_status"] == "rejected"
                assert case["history"][-1]["requested_state"] == dst.value
                # Even ops_manager cannot bypass the centralized matrix
                with pytest.raises(InvalidTransitionError):
                    validate_transition(src, dst, actor_id="owner1", actor_role="ops_manager", assigned_owner="owner1", note="ok", verified=True)

    assert allowed_count == sum(len(targets) for targets in ALLOWED_TRANSITIONS.values())
    assert allowed_count + rejected_count == 14 * 14


# ---------------------------------------------------------------------------
# 2. Call workflow & lifecycle tests
# ---------------------------------------------------------------------------
def test_happy_path_scheduled_calling_connected_completed(tmp_path):
    svc = make_service(tmp_path, dialler=ScriptedDialler([A.ANSWERED]))
    svc.import_csv(ONE_CSV)
    svc.fire(D)
    calls = svc.calls()
    assert len(calls) == 1
    row = calls[0]
    assert row["call_state"] == "S04"
    assert row["outcome"] == "Completed"
    history = svc.state_store.history(row["call_id"])
    states = [(h["previous_state"], h["new_state"]) for h in history if h["record_status"] == "accepted"]
    assert ("S01", "S02") in states
    assert ("S02", "S03") in states
    assert ("S03", "S04") in states


def test_missed_call_retry_then_answered_completes_S04(tmp_path):
    clk = Clock(T0)
    dial = ScriptedDialler([A.NO_ANSWER, A.ANSWERED])
    svc = make_service(tmp_path, dialler=dial, now=clk)
    svc.import_csv(ONE_CSV)
    svc.fire(D)
    case_id = svc.calls()[0]["call_id"]
    assert svc.calls()[0]["call_state"] == "S06"

    clk.advance(minutes=31)
    svc.run_due_retries()
    row = svc.call(case_id)
    assert row["call_state"] == "S04"
    assert row["outcome"] == "Completed"
    seq = [h["new_state"] for h in svc.state_store.history(case_id) if h["record_status"] == "accepted"]
    assert seq == ["S01", "S02", "S05", "S06", "S02", "S03", "S04"]


def test_retry_exhaustion_successful_fallback_reaches_S09_and_preserves_unresolved(tmp_path):
    clk = Clock(T0)
    dial = ScriptedDialler([A.NO_ANSWER, A.NO_ANSWER, A.NO_ANSWER])
    fb = FakeFallbackSender(should_succeed=True, channel="sms")
    svc = make_service(tmp_path, dialler=dial, now=clk, fallback_sender=fb)
    svc.import_csv(ONE_CSV)
    svc.fire(D)
    clk.advance(minutes=31)
    svc.run_due_retries()
    clk.advance(minutes=65)
    svc.run_due_retries()

    row = svc.calls()[0]
    assert row["call_state"] == "S09"
    assert row["outcome"] == "Unresolved"
    assert row["fallback_status"] == "sent"
    assert len(fb.sent) == 1
    # S09 -> S14 allowed once acknowledged by Ops
    res = svc.state_store.close_unresolved(row["call_id"], actor_id="ops1", actor_role="ops_manager", reason="Farmer confirmed SMS")
    assert res.current_state == CallState.CLOSED
    assert svc.call(row["call_id"])["outcome"] == "Unresolved"


def test_retry_exhaustion_failed_fallback_reaches_S12_and_preserves_unresolved(tmp_path):
    clk = Clock(T0)
    dial = ScriptedDialler([A.NO_ANSWER, A.NO_ANSWER, A.NO_ANSWER])
    fb = FakeFallbackSender(should_succeed=False, channel="sms", error="Carrier SMS rejected")
    svc = make_service(tmp_path, dialler=dial, now=clk, fallback_sender=fb)
    svc.db.execute("INSERT OR REPLACE INTO dash_settings(key, value) VALUES('default_ops_owner', 'ops_lead')")
    svc.db.commit()
    svc.import_csv(ONE_CSV)
    svc.fire(D)
    clk.advance(minutes=31)
    svc.run_due_retries()
    clk.advance(minutes=65)
    svc.run_due_retries()

    row = svc.calls()[0]
    assert row["call_state"] == "S12"
    assert row["outcome"] == "Unresolved"
    assert row["fallback_status"] == "failed"
    assert "Carrier SMS rejected" in row["fallback_error"]
    assert row["assigned_owner"] == "ops_lead"


def test_network_interrupted_recovery_and_processing_failed_workflows(tmp_path):
    clk = Clock(T0)
    # 1) Network drop on active call -> S07 -> S06 (free retry) -> S02 -> S03 -> S04
    dial = ScriptedDialler([A.FAILED, A.ANSWERED], errors=[NETWORK_DROP, ""])
    svc = make_service(tmp_path, dialler=dial, now=clk)
    svc.import_csv(ONE_CSV)
    svc.fire(D)
    cid = f"F1-{D.isoformat()}"
    case = svc.state_store.get_case(cid)
    assert case["call_state"] == "S06"
    hist_states = [h["new_state"] for h in case["history"] if h["record_status"] == "accepted"]
    assert "S07" in hist_states and "S06" in hist_states

    clk.advance(minutes=6)
    svc.run_due_retries()
    assert svc.state_store.get_case(cid)["call_state"] == "S04"

    # 2) Interrupted retry not found at provider -> S08 -> S12
    svc.db.execute(
        "INSERT OR REPLACE INTO dash_retries(farmer_id, call_date, attempt_no, due_at, status, note) VALUES(?,?,?,?,?,?)",
        ("F1", D.isoformat(), 2, T0.isoformat(), "calling", (clk.now - timedelta(minutes=25)).isoformat()),
    )
    svc.db.commit()
    svc.state_store.ensure_case("C-INT", farmer_id="F1", call_date=D.isoformat(), initial_state=CallState.CALLING)
    svc.state_store.transition("C-INT", CallState.PROCESSING_FAILED, reason="lost_call_not_found")
    svc.state_store.route_to_awaiting_human("C-INT", escalation_kind="ops", reason="Lost call")
    assert svc.state_store.get_case("C-INT")["call_state"] == "S12"

    # 3) Clarification Required S10 -> S06 (retry scheduled) and S10 -> S11 -> S12
    store = svc.state_store
    store.ensure_case("C-S10", farmer_id="F1", initial_state=CallState.CONNECTED)
    store.transition("C-S10", CallState.CLARIFICATION_REQUIRED, reason="ambiguous farmer response")
    assert store.get_case("C-S10")["call_state"] == "S10"
    store.transition("C-S10", CallState.RETRY_SCHEDULED, reason="clarification_retry_scheduled")
    assert store.get_case("C-S10")["call_state"] == "S06"

    store.ensure_case("C-S10-ESC", farmer_id="F1", initial_state=CallState.CLARIFICATION_REQUIRED)
    store.transition("C-S10-ESC", CallState.HUMAN_ESCALATION, reason="clarification_escalated")
    store.route_to_awaiting_human("C-S10-ESC", escalation_kind="ops", reason="Needs clarification")
    assert store.get_case("C-S10-ESC")["call_state"] == "S12"


def test_human_escalation_resolution_verification_and_reopen_workflow(tmp_path):
    svc = make_service(tmp_path)
    dial = ScriptedDialler(
        [A.ANSWERED],
        outputs={
            "ATT-1": {
                "call_summary": "Pests spreading",
                "acknowledged": "no",
                "farmer_issue": "severe leaf curl",
                "callback_time": "",
                "transcript": [],
            }
        },
    )
    visits = VisitCalls(
        svc,
        env={"TRUST_AI_WEBHOOK_SECRET": SECRET, "GATE0_VISIT_CALL_DELAY_HOURS": "0"},   # ACK-80: call at once here
        dialler=dial,
        trust_ai=FakeTrustAI(),
        background=False,
    )
    body = json.dumps({
        "event_id": "EV-ESC-1",
        "type": "visit_completed",
        "occurred_at": T0.isoformat(),
        "farmer_id": "TA-F001",
        "cycle_id": "TA-C001",
        "visit_id": "V-ESC-1",
    }).encode()
    code, _ = visits.handle_event(body, sign(SECRET, body))
    assert code == 202
    vcall = visits.calls()[0]
    assert vcall["outcome"] == "Human Escalation"
    assert vcall["call_state"] == "S12"
    assert vcall["assigned_owner"] == "agro_chetan"

    # Reopen from S13 -> S12 preserves Human Escalation outcome and history
    svc.state_store.resolve_case("EV-ESC-1", actor_id="agro_chetan", actor_role="agronomist", resolution_note="Visited plot")
    assert svc.state_store.get_case("EV-ESC-1")["call_state"] == "S13"
    svc.state_store.reopen_case("EV-ESC-1", actor_id="ops_1", actor_role="ops_manager", reopen_reason="Farmer reported recurrence")
    reopened = svc.state_store.get_case("EV-ESC-1")
    assert reopened["call_state"] == "S12"
    assert visits.calls()[0]["outcome"] == "Human Escalation"

    # Resolve again and verified close -> S14
    svc.state_store.resolve_case("EV-ESC-1", actor_id="agro_chetan", actor_role="agronomist", resolution_note="Sprayed treatment")
    svc.state_store.close_case("EV-ESC-1", actor_id="agro_chetan", actor_role="agronomist", verified=True, verification_note="Confirmed recovery")
    closed = svc.state_store.get_case("EV-ESC-1")
    assert closed["call_state"] == "S14"
    assert visits.calls()[0]["outcome"] == "Human Escalation"
    assert len(closed["history"]) >= 7


# ---------------------------------------------------------------------------
# 3. Linked scheduled callback tests (Decisions 6 & 7)
# ---------------------------------------------------------------------------
def test_linked_callback_preserves_parent_state_and_cancels_cleanly(tmp_path):
    clk = Clock(T0)
    dial = ScriptedDialler(
        [A.ANSWERED, A.ANSWERED],
        outputs=lambda aid: (
            {
                "call_summary": "Call back at 17:00",
                "callback_time": "17:00",
                "understood_weather": "callback",
                "stop_calls_requested": "no",
                "transcript": [],
            }
            if aid == "ATT-1"
            else {
                "call_summary": "Understood weather",
                "callback_time": "",
                "understood_weather": "yes",
                "stop_calls_requested": "no",
                "transcript": [],
            }
        ),
    )
    svc = make_service(tmp_path, dialler=dial, now=clk)
    svc.import_csv(ONE_CSV)
    svc.fire(D)

    parent_id = f"F1-{D.isoformat()}"
    parent_case = svc.state_store.get_case(parent_id)
    assert parent_case["call_state"] == "S04"
    assert svc.calls()[0]["outcome"] == "Follow-up Required"
    assert len(parent_case["linked_callbacks"]) == 1
    child_id = parent_case["linked_callbacks"][0]["case_id"]
    assert child_id.startswith("CB-")
    child_case = svc.state_store.get_case(child_id)
    assert child_case["call_state"] == "S01"
    assert child_case["parent_case_id"] == parent_id

    # Cancel scheduled callback before due time -> only child closes S14; parent untouched; run_due_callbacks won't dial
    svc.state_store.cancel_callback(child_id, actor_id="ops1", actor_role="ops_manager", reason="Farmer called helpline")
    assert svc.state_store.get_case(child_id)["call_state"] == "S14"
    assert svc.state_store.get_case(parent_id)["call_state"] == "S04"
    assert svc.calls()[0]["outcome"] == "Follow-up Required"

    clk.now = datetime(2026, 11, 5, 17, 1, tzinfo=IST)
    assert svc.run_due_callbacks(clk.now) == 0
    assert len(dial.calls) == 1

    # Executing a non-cancelled callback moves child cleanly to S04 while leaving parent untouched
    dial2 = ScriptedDialler(
        [A.ANSWERED, A.ANSWERED],
        outputs=lambda aid: (
            {
                "call_summary": "Callback at 18:00",
                "callback_time": "18:00",
                "understood_weather": "callback",
                "stop_calls_requested": "no",
                "transcript": [],
            }
            if aid == "ATT-1"
            else {
                "call_summary": "Delivered on callback",
                "callback_time": "",
                "understood_weather": "yes",
                "stop_calls_requested": "no",
                "transcript": [],
            }
        ),
    )
    clk2 = Clock(T0)
    (tmp_path / "run").mkdir(parents=True, exist_ok=True)
    svc2 = make_service(tmp_path / "run", dialler=dial2, now=clk2)
    svc2.import_csv(ONE_CSV)
    svc2.fire(D)
    child2_id = svc2.state_store.get_case(f"F1-{D.isoformat()}")["linked_callbacks"][0]["case_id"]
    clk2.now = datetime(2026, 11, 5, 18, 1, tzinfo=IST)
    assert svc2.run_due_callbacks(clk2.now) == 1
    assert svc2.state_store.get_case(child2_id)["call_state"] == "S04"


# ---------------------------------------------------------------------------
# 4. Stop-call governance tests (Decisions 8 & 11)
# ---------------------------------------------------------------------------
def test_stop_call_suspends_immediately_blocks_csv_resume_and_requires_ops_resume(tmp_path):
    clk = Clock(T0)
    dial = ScriptedDialler(
        [A.ANSWERED],
        outputs={
            "ATT-1": {
                "call_summary": "Please stop calling me",
                "callback_time": "17:00",
                "understood_weather": "declined",
                "stop_calls_requested": "yes",
                "transcript": [],
            }
        },
    )
    svc = make_service(tmp_path, dialler=dial, now=clk)
    svc.import_csv(ONE_CSV)
    svc.fire(D)

    # Suspended immediately on Day 1
    assert svc._is_paused("F1") is True
    assert svc.run_due_callbacks(clk.now) == 0
    svc.fire(D + timedelta(days=1))
    assert len(dial.calls) == 1

    # Ops approves permanently
    res = svc.state_store.approve_stop_request(
        "F1", actor_id="ops1", actor_role="ops_manager", approval_note="Verified farmer consent opt-out"
    )
    assert res["status"] == "approved"

    # CSV re-import cannot resume suppressed farmer
    svc.import_csv(ONE_CSV)
    assert svc._is_paused("F1") is True
    svc.fire(D + timedelta(days=2))
    assert len(dial.calls) == 1

    # Non-ops cannot resume; Ops resume without reason fails; documented Ops resume succeeds
    with pytest.raises(UnauthorizedTransitionError):
        svc.state_store.resume_calls("F1", actor_id="agro1", actor_role="agronomist", reason="Please")
    with pytest.raises(ValueError):
        svc.state_store.resume_calls("F1", actor_id="ops1", actor_role="ops_manager", reason="")
    svc.state_store.resume_calls("F1", actor_id="ops1", actor_role="ops_manager", reason="Farmer opted back in via IVR")
    assert svc._is_paused("F1") is False


# ---------------------------------------------------------------------------
# 5. Ownership & HTTP Role-Based Authorization Tests
# ---------------------------------------------------------------------------
def test_http_api_rbac_ownership_conflicts_and_mandatory_notes(tmp_path, monkeypatch):
    monkeypatch.setenv("GATE0_ADMIN_USER", "ops_lead")
    monkeypatch.setenv("GATE0_ADMIN_PASSWORD", "secret")
    monkeypatch.setenv("GATE0_API_TOKEN", "api-tok")

    svc = DashboardService(str(tmp_path / "rbac.db"), dialler=MockDialler(), env={"GATE0_WEATHER": "mock"})
    svc.db.execute("INSERT OR REPLACE INTO dash_settings(key, value) VALUES('eligible_owners', ?)", (json.dumps([
        {"owner": "agro_alice", "role": "agronomist"},
        {"owner": "ops_bob", "role": "ops_manager"},
    ]),))
    svc.db.commit()
    svc.state_store.ensure_case(
        "CASE-RBAC-1",
        farmer_id="F1",
        initial_state=CallState.AWAITING_HUMAN,
        assigned_owner="agro_alice",
        assigned_role="agronomist",
    )

    srv = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        make_handler(svc, {"*"}, token="api-tok", admin_user="ops_lead", admin_password="secret", require_auth=True),
    )
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def req_api(path, body=None, bearer=None):
        req = urllib.request.Request(
            base + path,
            data=json.dumps(body).encode() if body is not None else None,
            method="POST" if body is not None else "GET",
        )
        req.add_header("Content-Type", "application/json")
        if bearer:
            req.add_header("Authorization", f"Bearer {bearer}")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    try:
        tok_ops = create_session_token("ops_bob", role="ops_manager", ttl_seconds=3600)
        tok_agro_alice = create_session_token("agro_alice", role="agronomist", ttl_seconds=3600)
        tok_agro_other = create_session_token("agro_other", role="agronomist", ttl_seconds=3600)

        # Missing/empty resolution note rejected; non-assigned owner (including ops_manager!) gets 403
        code, _ = req_api("/api/cases/CASE-RBAC-1/resolve", {"resolution_note": "Tried as ops"}, bearer=tok_ops)
        assert code == 403
        code, _ = req_api("/api/cases/CASE-RBAC-1/resolve", {"resolution_note": "Other agro"}, bearer=tok_agro_other)
        assert code == 403
        code, _ = req_api("/api/cases/CASE-RBAC-1/resolve", {"resolution_note": ""}, bearer=tok_agro_alice)
        assert code == 400

        # Non-ops cannot reassign (403); ops reassigns -> assignment history updated
        code, _ = req_api("/api/cases/CASE-RBAC-1/assign", {"owner": "ops_bob", "reason": "Unauthorized"}, bearer=tok_agro_alice)
        assert code == 403
        code, body = req_api("/api/cases/CASE-RBAC-1/assign", {"owner": "ops_bob", "reason": "Regional handoff", "role": "ops_manager"}, bearer=tok_ops)
        assert code == 200 and body["assigned_owner"] == "ops_bob"

        # Now ops_bob (the assigned owner) resolves S12 -> S13, stale expected_version -> 409
        v_before = body["version"]
        code, _ = req_api("/api/cases/CASE-RBAC-1/resolve", {"resolution_note": "stale", "expected_version": v_before - 1}, bearer=tok_ops)
        assert code == 409
        code, resolved = req_api("/api/cases/CASE-RBAC-1/resolve", {"resolution_note": "Advised farmer", "expected_version": v_before}, bearer=tok_ops)
        assert code == 200 and resolved["call_state"] == "S13"

        # Unverified closure rejected (400); non-owner close rejected (403); verified owner close -> S14
        code, _ = req_api("/api/cases/CASE-RBAC-1/close", {"verified": False, "verification_note": "nope"}, bearer=tok_ops)
        assert code == 400
        code, _ = req_api("/api/cases/CASE-RBAC-1/close", {"verified": True, "verification_note": "ok"}, bearer=tok_agro_alice)
        assert code == 403
        code, closed = req_api("/api/cases/CASE-RBAC-1/close", {"verified": True, "verification_note": "Confirmed ok"}, bearer=tok_ops)
        assert code == 200 and closed["call_state"] == "S14"
    finally:
        srv.shutdown()
        srv.server_close()


def test_auto_assign_falls_back_to_unassigned_queue_without_owners(tmp_path):
    dial = ScriptedDialler([A.NO_ANSWER, A.NO_ANSWER, A.NO_ANSWER])
    fb = FakeFallbackSender(should_succeed=False)
    clk = Clock(T0)
    svc = make_service(tmp_path, dialler=dial, now=clk, fallback_sender=fb)
    svc.import_csv(ONE_CSV)
    svc.fire(D)
    clk.advance(minutes=31)
    svc.run_due_retries()
    clk.advance(minutes=65)
    svc.run_due_retries()
    row = svc.calls()[0]
    assert row["call_state"] == "S12"
    assert row["assigned_owner"] == ""


# ---------------------------------------------------------------------------
# 6. Reliability, idempotency, concurrency & audit immutability tests
# ---------------------------------------------------------------------------
def test_duplicate_out_of_order_concurrency_rollback_and_append_only_triggers(tmp_path):
    svc = make_service(tmp_path)
    store = svc.state_store
    store.ensure_case("CASE-REL", farmer_id="F1", initial_state=CallState.CALLING)

    # Accepted webhook with provider_event_id and attempt=2, ts=10:05
    r1 = store.transition(
        "CASE-REL",
        CallState.CONNECTED,
        reason="answered",
        actor_id="system",
        actor_role="telephony",
        event_source="provider_webhook",
        provider_event_id="EVT-100",
        event_ts="2026-11-05T10:05:00+05:30",
        attempt_no=2,
        is_provider_event=True,
    )
    assert r1.applied is True and r1.status == "accepted"

    # Duplicate event -> ignored duplicate
    r_dup = store.transition(
        "CASE-REL",
        CallState.COMPLETED,
        reason="duplicate",
        actor_id="system",
        actor_role="telephony",
        event_source="provider_webhook",
        provider_event_id="EVT-100",
        event_ts="2026-11-05T10:06:00+05:30",
        attempt_no=2,
        is_provider_event=True,
    )
    assert r_dup.applied is False and r_dup.reason == "duplicate_event"
    assert store.get_case("CASE-REL")["call_state"] == "S03"

    # Stale attempt / older timestamp -> ignored outdated_attempt
    r_old = store.transition(
        "CASE-REL",
        CallState.NO_ANSWER,
        reason="late missed attempt 1",
        actor_id="system",
        actor_role="telephony",
        event_source="provider_webhook",
        provider_event_id="EVT-099",
        event_ts="2026-11-05T10:01:00+05:30",
        attempt_no=1,
        is_provider_event=True,
    )
    assert r_old.applied is False and r_old.reason == "outdated_attempt"
    assert store.get_case("CASE-REL")["call_state"] == "S03"

    # Concurrency conflict
    with pytest.raises(ConcurrencyConflictError):
        store.transition("CASE-REL", CallState.COMPLETED, reason="done", expected_version=999)

    # The rest is SQLite only: on Postgres every statement saves by itself (see db.py), so there is nothing to undo, and
    # the append-only triggers are not installed there.
    if os.environ.get("GATE0_TEST_DATABASE_URL"):
        return

    # Atomic rollback if history insert fails
    orig_insert = store._insert_history_row
    def boom(*args, **kwargs):
        raise RuntimeError("simulated disk error")
    store._insert_history_row = boom
    try:
        with pytest.raises(RuntimeError):
            store.transition("CASE-REL", CallState.COMPLETED, reason="should rollback")
    finally:
        store._insert_history_row = orig_insert
    assert store.get_case("CASE-REL")["call_state"] == "S03"

    # Append-only SQLite triggers forbid UPDATE and DELETE on call_state_history
    with pytest.raises(sqlite3.DatabaseError):
        svc.db.execute("UPDATE call_state_history SET reason='tampered' WHERE case_id='CASE-REL'")
    with pytest.raises(sqlite3.DatabaseError):
        svc.db.execute("DELETE FROM call_state_history WHERE case_id='CASE-REL'")


# ---------------------------------------------------------------------------
# 7. Historical Migration Tests (Pre-ACK-76 SQLite fixture, idempotency, CHECKs)
# ---------------------------------------------------------------------------
def test_pre_ack76_migration_covers_all_categories_and_is_idempotent(tmp_path):
    db_path = tmp_path / "legacy_pre_ack76.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE dash_farmers (
            farmer_id TEXT PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '',
            phone TEXT NOT NULL DEFAULT '',
            village TEXT NOT NULL DEFAULT '',
            district TEXT NOT NULL DEFAULT '',
            state TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE dash_results (
            farmer_id TEXT NOT NULL,
            call_date TEXT NOT NULL,
            status TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            weather TEXT NOT NULL DEFAULT '',
            attempt_id TEXT NOT NULL DEFAULT '',
            mode TEXT NOT NULL DEFAULT '',
            language TEXT NOT NULL DEFAULT 'hi',
            duration_s INTEGER NOT NULL DEFAULT 0,
            call_summary TEXT NOT NULL DEFAULT '',
            callback_time TEXT NOT NULL DEFAULT '',
            understood_weather TEXT NOT NULL DEFAULT '',
            stop_calls_requested TEXT NOT NULL DEFAULT '',
            transcript TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT '',
            outcome TEXT CHECK (outcome IS NULL OR outcome IN ('Completed','Follow-up Required','Human Escalation','Unresolved')),
            PRIMARY KEY (farmer_id, call_date)
        );
        CREATE TABLE dash_retries (
            farmer_id TEXT NOT NULL,
            call_date TEXT NOT NULL,
            attempt_no INT NOT NULL,
            due_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            note TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (farmer_id, call_date, attempt_no)
        );
        CREATE TABLE dash_callbacks (
            farmer_id TEXT NOT NULL,
            due_at TEXT NOT NULL,
            source_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            note TEXT NOT NULL DEFAULT '',
            attempt_id TEXT NOT NULL DEFAULT '',
            call_summary TEXT NOT NULL DEFAULT '',
            understood_weather TEXT NOT NULL DEFAULT '',
            requested_text TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (farmer_id, due_at)
        );
        CREATE TABLE dash_messages (
            farmer_id TEXT NOT NULL,
            call_date TEXT NOT NULL,
            kind TEXT NOT NULL,
            channel TEXT NOT NULL DEFAULT 'email',
            status TEXT NOT NULL DEFAULT 'sent',
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (farmer_id, call_date, kind)
        );
        CREATE TABLE dash_live (
            farmer_id TEXT PRIMARY KEY,
            kind TEXT NOT NULL DEFAULT 'daily',
            call_date TEXT NOT NULL,
            attempt_no INT NOT NULL DEFAULT 1,
            state TEXT NOT NULL DEFAULT 'queued',
            since TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE dash_stops (
            farmer_id TEXT NOT NULL,
            call_date TEXT NOT NULL,
            recorded_at TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (farmer_id, call_date)
        );
        CREATE TABLE visit_calls (
            event_id TEXT PRIMARY KEY,
            received_at TEXT NOT NULL DEFAULT '',
            event_type TEXT NOT NULL DEFAULT 'visit_completed',
            farmer_id TEXT NOT NULL,
            agronomist TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL,
            acknowledged TEXT NOT NULL DEFAULT '',
            farmer_issue TEXT NOT NULL DEFAULT '',
            callback_time TEXT NOT NULL DEFAULT '',
            outcome TEXT CHECK (outcome IS NULL OR outcome IN ('Completed','Follow-up Required','Human Escalation','Unresolved')),
            updated_at TEXT NOT NULL DEFAULT ''
        );
        """
    )
    # 1. Live queued row -> S01
    conn.execute("INSERT INTO dash_results(farmer_id, call_date, status, outcome, updated_at) VALUES('F1','2026-11-01','queued',NULL,'2026-11-01T08:00:00+05:30')")
    conn.execute("INSERT INTO dash_live VALUES('F1','daily','2026-11-01',1,'queued','2026-11-01T08:00:00+05:30')")
    # 2. Active live calling -> S02
    conn.execute("INSERT INTO dash_results(farmer_id, call_date, status, outcome, updated_at) VALUES('F2','2026-11-01','calling',NULL,'2026-11-01T08:05:00+05:30')")
    conn.execute("INSERT INTO dash_live VALUES('F2','daily','2026-11-01',1,'calling','2026-11-01T08:05:00+05:30')")
    # 3. Completed + Completed -> S04
    conn.execute("INSERT INTO dash_results(farmer_id, call_date, status, understood_weather, outcome, updated_at) VALUES('F3','2026-11-01','answered','yes','Completed','2026-11-01T09:00:00+05:30')")
    # 4. Answered + pending callback -> parent S04 + Follow-up Required + linked CB child S01
    conn.execute("INSERT INTO dash_results(farmer_id, call_date, status, callback_time, understood_weather, outcome, updated_at) VALUES('F4','2026-11-01','answered','17:00','no_response','Follow-up Required','2026-11-01T09:10:00+05:30')")
    conn.execute("INSERT INTO dash_callbacks(farmer_id, due_at, source_date, status, updated_at) VALUES('F4','2026-11-01T17:00:00+05:30','2026-11-01','pending','2026-11-01T09:10:00+05:30')")
    # 5. Unanswered with retry queued -> S06
    conn.execute("INSERT INTO dash_results(farmer_id, call_date, status, outcome, updated_at) VALUES('F5','2026-11-01','no_answer',NULL,'2026-11-01T09:30:00+05:30')")
    conn.execute("INSERT INTO dash_retries VALUES('F5','2026-11-01',1,'2026-11-01T10:00:00+05:30','pending','','2026-11-01T09:30:00+05:30')")
    # 6. Exhausted unresolved with fallback message sent -> S09 + Unresolved
    conn.execute("INSERT INTO dash_results(farmer_id, call_date, status, outcome, updated_at) VALUES('F6','2026-11-01','no_answer','Unresolved','2026-11-01T11:00:00+05:30')")
    conn.execute("INSERT INTO dash_messages VALUES('F6','2026-11-01','missed','email','sent','','2026-11-01T11:01:00+05:30')")
    # 7. Exhausted unresolved with failed fallback -> S12 + Unresolved
    conn.execute("INSERT INTO dash_results(farmer_id, call_date, status, outcome, updated_at) VALUES('F7','2026-11-01','no_answer','Unresolved','2026-11-01T11:15:00+05:30')")
    conn.execute("INSERT INTO dash_messages VALUES('F7','2026-11-01','missed','email','failed','SMTP timeout','2026-11-01T11:16:00+05:30')")
    # 8. Stop-call / escalation -> S12 + Human Escalation
    conn.execute("INSERT INTO dash_results(farmer_id, call_date, status, stop_calls_requested, outcome, updated_at) VALUES('F8','2026-11-01','answered','yes','Human Escalation','2026-11-01T11:30:00+05:30')")
    # 9. Ambiguous / contradictory row -> flagged ambiguous & S12
    conn.execute("INSERT INTO dash_results(farmer_id, call_date, status, outcome, updated_at) VALUES('F9','2026-11-01','no_answer','Completed','2026-11-01T11:45:00+05:30')")
    # 10. Pre-change visit_calls rows
    conn.execute("INSERT INTO visit_calls VALUES('EV-M1','2026-11-01T12:00:00+05:30','visit_completed','F1','agro1','completed','yes','','','Completed','2026-11-01T12:01:00+05:30')")
    conn.execute("INSERT INTO visit_calls VALUES('EV-M2','2026-11-01T12:05:00+05:30','visit_completed','F1','agro1','completed','no','pest damage','','Human Escalation','2026-11-01T12:06:00+05:30')")
    conn.commit()

    rep1 = migrate_call_states(conn, now=datetime(2026, 11, 1, 13, 0, tzinfo=IST))
    assert rep1["migrated"] == 12  # 9 dash_results + 1 linked callback + 2 visit_calls
    assert rep1["ambiguous_count"] == 1
    assert rep1["ambiguous"][0]["case_id"] == "F9-2026-11-01"

    cases = {r[0]: r[1:] for r in conn.execute(
        "SELECT case_id, call_state, parent_case_id, migration_flag FROM call_cases"
    ).fetchall()}
    assert cases["F1-2026-11-01"][0] == "S01"
    assert cases["F2-2026-11-01"][0] == "S02"
    assert cases["F3-2026-11-01"][0] == "S04"
    assert cases["F4-2026-11-01"][0] == "S04"
    cb_id = callback_case_id("F4", "2026-11-01T17:00:00+05:30")
    assert cases[cb_id][0] == "S01" and cases[cb_id][1] == "F4-2026-11-01"
    assert cases["F5-2026-11-01"][0] == "S06"
    assert cases["F6-2026-11-01"][0] == "S09"
    assert cases["F7-2026-11-01"][0] == "S12"
    assert cases["F8-2026-11-01"][0] == "S12"
    assert cases["F9-2026-11-01"][0] == "S12" and cases["F9-2026-11-01"][2] == "ambiguous"
    assert cases["EV-M1"][0] == "S04"
    assert cases["EV-M2"][0] == "S12"

    # Every call case satisfies CHECK constraint & no fabricated intermediate steps
    bad = conn.execute("SELECT COUNT(*) FROM call_cases WHERE call_state NOT IN ('" + "','".join(s.value for s in CallState) + "')").fetchone()[0]
    assert bad == 0
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO call_cases(case_id, source_table, call_state, created_at, updated_at) VALUES('BAD','dash_results','S99','x','x')")

    # ACK-75 outcomes untouched in source tables
    outcomes = dict(conn.execute("SELECT farmer_id, outcome FROM dash_results").fetchall())
    assert outcomes["F3"] == "Completed"
    assert outcomes["F4"] == "Follow-up Required"
    assert outcomes["F6"] == "Unresolved"
    assert outcomes["F8"] == "Human Escalation"
    assert set(v for v in outcomes.values() if v is not None) <= {o.value for o in CallOutcome}

    # History has exactly 1 baseline migrated entry per case (no fabricated steps)
    assert conn.execute("SELECT COUNT(*) FROM call_state_history WHERE case_id='F3-2026-11-01'").fetchone()[0] == 1

    # Second run is completely idempotent
    rep2 = migrate_call_states(conn, now=datetime(2026, 11, 1, 13, 5, tzinfo=IST))
    assert rep2["migrated"] == 0
    assert rep2["ambiguous_count"] == 0
    conn.close()


def test_migrate_db_includes_all_ack76_tables():
    for tbl in ("call_cases", "call_state_history", "case_assignment_history", "stop_call_requests", "processed_call_events"):
        assert tbl in TABLES
