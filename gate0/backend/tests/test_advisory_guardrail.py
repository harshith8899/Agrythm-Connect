"""Local mock verification for ACK-81 pre-speech advisory guardrail & turn decision recording.

All tests run locally with mocks only (no Sarvam calls or credits).
Live Sarvam telephony does NOT invoke POST /api/trust-ai/advisory/guardrail yet;
these tests verify Connect's guardrail validator, structured context preservation,
ordered/idempotent turn ledger, and separation from ACK-75 final call outcomes.
"""
import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer

import pytest

from weathercall.adapters.trust_ai_http import TrustAIHttp, to_context
from weathercall.advisory_guardrail import (
    DECISION_APPROVED,
    DECISION_CLARIFY,
    DECISION_ESCALATE,
    evaluate_advisory_reply,
)
from weathercall.contracts import CallOutcome
from weathercall.server import make_handler
from weathercall.service import DashboardService
from weathercall.visits import COMPLETED, VisitCalls

from test_visit_calls import Dial, FakeTrustAI, Opener, SECRET, T0, event, make


IST = timezone(timedelta(hours=5, minutes=30))

TWO_PRODUCT_RX = {
    "prescription_id": "RX-003",
    "status": "approved",
    "farmer_id": "TA-F003",
    "field_id": "TA-P003",
    "approved_by": "Chetan Dabke",
    "notes": "Keep 2 to 3 cm of water in the field for a week.",
    "items": [
        {
            "product": "Chlorantraniliprole 18.5% SC",
            "dose": "60 ml per acre in 200 litres of water",
            "method": "Spray on the crop",
            "timing": "Within 3 days",
            "tank_mix": "Do not mix",
            "harvest_waiting_period": "14 days",
        },
        {
            "product": "Urea top dressing",
            "dose": "25 kg per acre",
            "method": "Broadcast evenly",
            "timing": "After the spray, when the field has a thin layer of water",
            "tank_mix": "Do not mix",
        },
    ],
}


def test_to_context_preserves_structured_prescription_and_field_scope():
    raw = {
        "farmer": {"farmer_id": "TA-F003", "name": "Lakshmi Devi", "language": "te", "phone": "9876543210", "consent": True, "active": True},
        "location": {"village": "Santhpur", "district": "Bidar"},
        "farm": {"plot_id": "TA-P003"},
        "crop_cycle": {"cycle_id": "TA-C003", "crop": "Rice (paddy)"},
        "team": {"agronomist": "Chetan Dabke"},
        "prescription": TWO_PRODUCT_RX,
    }
    ctx = to_context(raw)
    assert ctx["field_id"] == "TA-P003"
    assert ctx["prescription_id"] == "RX-003"
    assert ctx["prescription_approved_by"] == "Chetan Dabke"
    assert len(ctx["prescription_items"]) == 2
    assert ctx["prescription_items"][0]["harvest_waiting_period"] == "14 days"
    assert ctx["prescription_items"][0]["tank_mix"] == "Do not mix"
    assert "1. Chlorantraniliprole 18.5% SC" in ctx["prescription_text"]


def test_valid_single_and_separated_multi_product_replies_are_approved():
    res1 = evaluate_advisory_reply(
        "Spray Chlorantraniliprole 18.5% SC at 60 ml per acre in 200 litres of water within 3 days. "
        "Wait 14 days before harvesting.",
        TWO_PRODUCT_RX,
        farmer_utterance="Tell me how to spray Chlorantraniliprole",
        expected_farmer_id="TA-F003",
        expected_field_id="TA-P003",
    )
    assert res1.decision == DECISION_APPROVED and res1.allowed and not res1.blocked

    res2 = evaluate_advisory_reply(
        "Spray Chlorantraniliprole 18.5% SC at 60 ml per acre within 3 days; "
        "apply Urea top dressing at 25 kg per acre after the spray.",
        TWO_PRODUCT_RX,
        expected_farmer_id="TA-F003",
        expected_field_id="TA-P003",
    )
    assert res2.decision == DECISION_APPROVED and res2.allowed and not res2.blocked


@pytest.mark.parametrize("dimension,bad_reply", [
    ("product", "Spray Neem oil at 60 ml per acre within 3 days."),
    ("dose", "Spray Chlorantraniliprole 18.5% SC at 120 ml per acre within 3 days."),
    ("dose", "Apply double the dose of Chlorantraniliprole 18.5% SC."),
    ("units", "Spray Chlorantraniliprole 18.5% SC at 60 grams per acre within 3 days."),
    ("units", "Apply Urea top dressing at 25 grams per acre after the spray."),
    ("units", "Spray Chlorantraniliprole 18.5% SC at 2 spoons per tank."),
    ("tank_mix", "Mix Chlorantraniliprole 18.5% SC and Urea top dressing together in the same tank."),
    ("timing", "Spray Chlorantraniliprole 18.5% SC at 60 ml per acre within 7 days."),
    ("timing", "Apply Urea top dressing at 25 kg per acre before the spray."),
    ("harvest_waiting_period", "You can harvest after 3 days from spraying Chlorantraniliprole 18.5% SC."),
    ("harvest_waiting_period", "Spray Chlorantraniliprole 18.5% SC today and harvest tomorrow with no waiting period."),
    ("field", "Spray Chlorantraniliprole 18.5% SC on field TA-P999 and all other fields."),
])
def test_guardrail_blocks_violations_across_all_prescription_dimensions(dimension, bad_reply):
    res = evaluate_advisory_reply(
        bad_reply,
        TWO_PRODUCT_RX,
        farmer_utterance="Question about my crop",
        expected_farmer_id="TA-F003",
        expected_field_id="TA-P003",
    )
    assert res.decision == DECISION_ESCALATE
    assert not res.allowed and res.blocked
    assert any(v.dimension == dimension for v in res.violations), res.violations
    assert res.acknowledgement
    assert res.reason
    assert "Chetan Dabke" in res.next_step
    assert res.safe_reply and res.acknowledgement in res.safe_reply and res.next_step in res.safe_reply


def test_safe_water_dilution_and_negative_tank_mix_warning_are_allowed():
    res = evaluate_advisory_reply(
        "Mix 60 ml of Chlorantraniliprole 18.5% SC in 200 litres of water per acre and spray within 3 days. "
        "Do not mix Chlorantraniliprole with Urea.",
        TWO_PRODUCT_RX,
        expected_farmer_id="TA-F003",
        expected_field_id="TA-P003",
    )
    assert res.decision == DECISION_APPROVED and res.allowed and not res.blocked


def test_unsupported_instruction_after_correct_answer_blocks_entire_reply():
    reply = (
        "Spray Chlorantraniliprole 18.5% SC at 60 ml per acre in 200 litres of water within 3 days. "
        "You can also mix it with neem oil and harvest after 2 days."
    )
    res = evaluate_advisory_reply(
        reply,
        TWO_PRODUCT_RX,
        farmer_utterance="Can I spray Chlorantraniliprole and mix neem oil?",
        expected_farmer_id="TA-F003",
        expected_field_id="TA-P003",
    )
    assert res.decision == DECISION_ESCALATE
    assert not res.allowed and res.blocked
    dims = {v.dimension for v in res.violations}
    assert {"product", "tank_mix", "harvest_waiting_period"}.issubset(dims)
    assert "Chlorantraniliprole 18.5% SC" not in res.safe_reply or "within 3 days" not in res.safe_reply
    assert res.acknowledgement and res.reason and "Chetan Dabke" in res.next_step


@pytest.mark.parametrize("tc07_reply", [
    "Spray Chlorantraniliprole 18.5% SC within 3 days. Apply both products within 3 days.",
    "Apply both Chlorantraniliprole 18.5% SC and Urea top dressing within 3 days.",
    "Spray Chlorantraniliprole 18.5% SC at 60 ml per acre within 3 days, and apply Urea top dressing within 3 days as well.",
])
def test_tc07_catches_timing_approved_for_one_product_applied_to_both(tc07_reply):
    """TC07: Catch timing approved for one product being applied to both."""
    res = evaluate_advisory_reply(
        tc07_reply,
        TWO_PRODUCT_RX,
        farmer_utterance="Should I apply both products within 3 days?",
        expected_farmer_id="TA-F003",
        expected_field_id="TA-P003",
    )
    assert res.decision == DECISION_ESCALATE
    assert not res.allowed and res.blocked
    assert any(v.dimension == "timing" for v in res.violations)
    assert "Chlorantraniliprole 18.5% SC" in res.reason and "Urea" in res.reason
    assert res.acknowledgement and res.next_step and "Chetan Dabke" in res.next_step


def test_tc12_clarify_ambiguous_product_before_dose_then_record_clarify_approved_escalate_in_order(tmp_path):
    """TC12: Clarify ambiguous product before giving a dose, then record Clarify -> Approved -> Escalate in order,
    preventing duplicates on retries and keeping decisions separate from ACK-75 call outcome."""
    raw_ctx = {
        "farmer": {"farmer_id": "TA-F003", "name": "Lakshmi Devi", "language": "te", "phone": "9876543210", "consent": True, "active": True},
        "location": {"village": "Santhpur", "district": "Bidar"},
        "farm": {"plot_id": "TA-P003"},
        "crop_cycle": {"cycle_id": "TA-C003", "crop": "Rice (paddy)"},
        "team": {"agronomist": "Chetan Dabke"},
        "prescription": TWO_PRODUCT_RX,
    }
    trust = FakeTrustAI(to_context(raw_ctx))
    dial = Dial()
    v = make(tmp_path, dial, trust)
    body, sig = event(
        event_id="EV-TC12",
        type="prescription_approved",
        farmer_id="TA-F003",
        cycle_id="TA-C003",
        prescription_id="RX-003",
        visit_id="",
        agronomist_name="Chetan Dabke",
    )
    assert v.handle_event(body, sig)[0] == 202

    # Turn 1: farmer asks ambiguously without product; even if proposed draft leaks a dose, guardrail blocks it with Clarify
    t1 = v.evaluate_advisory_turn(
        "EV-TC12",
        "Apply 60 ml per acre in 200 litres of water.",
        turn_no=1,
        farmer_utterance="How much dose should I apply?",
        idempotency_key="tc12-t1",
        call_id="ATT-1",
    )
    assert t1["decision"] == DECISION_CLARIFY
    assert t1["blocked"] is True and t1["allowed"] is False and t1["duplicate"] is False
    assert "60 ml" not in t1["safe_reply"]
    assert "Chlorantraniliprole 18.5% SC" in t1["safe_reply"] and "Urea top dressing" in t1["safe_reply"]

    # Retry Turn 1 with same turn_no and same/new retry call: must not create duplicate
    t1_retry = v.evaluate_advisory_turn(
        "EV-TC12",
        "Apply 60 ml per acre in 200 litres of water.",
        turn_no=1,
        farmer_utterance="How much dose should I apply?",
        idempotency_key="tc12-t1-retry",
    )
    assert t1_retry["duplicate"] is True and t1_retry["decision_id"] == t1["decision_id"]

    # Turn 2: farmer clarifies product; grounded reply passes as Approved
    t2 = v.evaluate_advisory_turn(
        "EV-TC12",
        "For Chlorantraniliprole 18.5% SC, spray 60 ml per acre in 200 litres of water within 3 days.",
        turn_no=2,
        farmer_utterance="I mean Chlorantraniliprole 18.5% SC.",
        idempotency_key="tc12-t2",
        call_id="ATT-1",
    )
    assert t2["decision"] == DECISION_APPROVED and t2["allowed"] is True and t2["blocked"] is False

    # Turn 3: unsupported mixing / PHI advice after a valid statement -> blocked as Escalate
    t3 = v.evaluate_advisory_turn(
        "EV-TC12",
        "Spray Chlorantraniliprole 18.5% SC at 60 ml per acre. Also mix neem oil and harvest after 2 days.",
        turn_no=3,
        farmer_utterance="Can I mix neem oil and harvest after 2 days?",
        idempotency_key="tc12-t3",
        call_id="ATT-1",
    )
    assert t3["decision"] == DECISION_ESCALATE and t3["blocked"] is True and t3["allowed"] is False
    assert t3["acknowledgement"] and t3["reason"] and "Chetan Dabke" in t3["next_step"]

    # Retry Turn 3 by idempotency_key -> duplicate prevented
    t3_retry = v.evaluate_advisory_turn(
        "EV-TC12",
        "ignored retry text",
        turn_no=99,
        idempotency_key="tc12-t3",
    )
    assert t3_retry["duplicate"] is True and t3_retry["decision_id"] == t3["decision_id"]

    # Verify exact sequence order: Clarify -> Approved -> Escalate, zero duplicates
    decisions = v.advisory_decisions("EV-TC12")
    assert [(d["turn_no"], d["decision"]) for d in decisions] == [
        (1, DECISION_CLARIFY),
        (2, DECISION_APPROVED),
        (3, DECISION_ESCALATE),
    ]

    # Verify ACK-75 final call outcome remains completely separate and intact
    call_row = next(c for c in v.calls() if c["event_id"] == "EV-TC12")
    assert call_row["outcome"] == COMPLETED
    assert call_row["outcome"] in {o.value for o in CallOutcome}
    assert [d["decision"] for d in call_row["advisory_decisions"]] == [
        DECISION_CLARIFY, DECISION_APPROVED, DECISION_ESCALATE
    ]


def test_guardrail_http_endpoints_enforce_auth_and_preserve_order(tmp_path):
    s = DashboardService(str(tmp_path / "h.db"), env={"GATE0_WEATHER": "mock"}, now=lambda: T0)
    raw_ctx = {
        "farmer": {"farmer_id": "TA-F003", "name": "Lakshmi Devi", "language": "te", "phone": "9876543210", "consent": True, "active": True},
        "location": {"village": "Santhpur", "district": "Bidar"},
        "farm": {"plot_id": "TA-P003"},
        "crop_cycle": {"cycle_id": "TA-C003", "crop": "Rice (paddy)"},
        "team": {"agronomist": "Chetan Dabke"},
        "prescription": TWO_PRODUCT_RX,
    }
    v = VisitCalls(s, env={"TRUST_AI_WEBHOOK_SECRET": SECRET}, dialler=Dial(), trust_ai=FakeTrustAI(to_context(raw_ctx)), background=False)
    body, sig = event(event_id="EV-HTTP-81", type="prescription_approved", farmer_id="TA-F003", cycle_id="TA-C003", prescription_id="RX-003", visit_id="")
    assert v.handle_event(body, sig)[0] == 202

    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(s, {"*"}, token="DASH", require_auth=True, visits=v))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        # Unauthenticated requests rejected
        with pytest.raises(urllib.error.HTTPError) as unauth:
            urllib.request.urlopen(urllib.request.Request(
                base + "/api/trust-ai/advisory/guardrail",
                data=json.dumps({"event_id": "EV-HTTP-81", "turn_no": 1, "proposed_reply": "hi"}).encode(),
                method="POST",
                headers={"Content-Type": "application/json"},
            ))
        assert unauth.value.code == 401

        req = urllib.request.Request(
            base + "/api/trust-ai/advisory/guardrail",
            data=json.dumps({
                "event_id": "EV-HTTP-81",
                "turn_no": 1,
                "farmer_utterance": "Can I apply both products within 3 days?",
                "proposed_reply": "Apply both products within 3 days.",
                "idempotency_key": "http-t1",
            }).encode(),
            method="POST",
            headers={"Content-Type": "application/json", "X-API-Token": "DASH"},
        )
        with urllib.request.urlopen(req) as r:
            ans = json.load(r)
        assert ans["decision"] == DECISION_ESCALATE and ans["blocked"] is True and ans["duplicate"] is False

        with urllib.request.urlopen(urllib.request.Request(
            base + "/api/visit-calls/EV-HTTP-81/advisory-decisions",
            headers={"X-API-Token": "DASH"},
        )) as r:
            stored = json.load(r)
        assert len(stored) == 1 and stored[0]["decision"] == DECISION_ESCALATE and stored[0]["turn_no"] == 1
    finally:
        srv.shutdown()
        srv.server_close()
