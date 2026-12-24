"""ACK-89, the after-spray verification (user, 10 Dec 2026):
- The advisory call asks when the farmer plans to spray; the time is recorded only. The check call still goes at 08:00
  the next morning (user: keep next morning; guardrail GR-11).
- The check call records when he actually sprayed and whether he followed the dose, tank mix and method. A deviation is
  logged and goes to the agronomist (SME) for review.
- Not sprayed: the barrier is recorded (input unavailable, labour, weather, money, did not understand, other). No
  automatic follow-up call.
- A person is notified only when the farmer did not understand the procedure (the advisory steps, or "did not
  understand" as the reason for not spraying)."""
from datetime import datetime

from test_fpo_calls import ev, heard, row, setup
from test_visit_calls import IST
from weathercall.contracts import AttemptStatus
from weathercall.visits import BARRIERS, COMPLETED, ESCALATION, FOLLOW_UP, classify

NOW = {"GATE0_ADVISORY_FPO_WAIT": "0"}
NEXT_8 = datetime(2026, 12, 3, 8, 0, tzinfo=IST)


def _alerts(v):
    # no Gemini in the tests: the written message is not put into Kannada, which is told to the team
    return [(a["kind"], a["text"]) for a in v._service.alerts() if a["kind"] != "message_not_translated"]


def _check(tmp_path, **spray_out):
    v, dial, clock = setup(tmp_path, out=heard(procured="yes", understood="yes", planned_spray_at="2026-12-02 17:00"),
                           env=NOW)
    v.handle_event(*ev())
    dial.out = heard(acknowledged="", **spray_out)
    clock.at = NEXT_8
    v.run_due_retries()
    return v, row(v, "SC-EV-RX")


def test_the_planned_spray_time_is_recorded_but_the_check_stays_next_morning(tmp_path):
    v, sc = _check(tmp_path, sprayed="yes")
    assert row(v, "EV-RX")["spray"]["planned_spray_at"] == "2026-12-02 17:00"
    assert sc["received_at"] < NEXT_8.isoformat() and sc["status"] == "completed"


def test_sprayed_as_advised_records_the_time_and_completes(tmp_path):
    v, sc = _check(tmp_path, sprayed="yes", spray_time="2026-12-02 17:30")
    assert sc["outcome"] == COMPLETED and sc["spray"]["spray_time"] == "2026-12-02 17:30"
    assert not [a for a in _alerts(v) if a[0].startswith("spray")]


def test_a_deviation_is_logged_and_goes_to_the_agronomist(tmp_path):
    v, sc = _check(tmp_path, sprayed="yes", spray_time="2026-12-02 17:30", deviation="used 5 g per litre, not 2.5 g")
    assert sc["outcome"] == ESCALATION and "5 g per litre" in sc["spray"]["deviation"]
    assert sc["call_state"] == "S12"                                 # Awaiting Human
    assert any(k == "spray_deviation" and "5 g per litre" in t for k, t in _alerts(v))


def test_small_differences_are_only_recorded(tmp_path):
    """User, 10 Dec 2026: only a higher dose, another product mixed in or a crop problem go to the agronomist; small
    things (his own measure, a skipped step, the time of day, the sprayer) are recorded on the call only."""
    v, sc = _check(tmp_path, sprayed="yes", spray_notes="one cap of the powder in the tank; sprayed in the morning")
    assert sc["outcome"] == COMPLETED and "one cap" in sc["spray"]["spray_notes"]
    assert not _alerts(v) and sc["call_state"] != "S12"


def test_not_sprayed_records_the_barrier_without_a_follow_up_call(tmp_path):
    v, sc = _check(tmp_path, sprayed="no", barrier="labour")
    assert sc["outcome"] == FOLLOW_UP and sc["spray"]["barrier"] == "labour" and "labour" in sc["next_action"]
    assert not sc.get("next_try_at") and not _alerts(v)


def test_not_sprayed_because_he_did_not_understand_notifies_a_person(tmp_path):
    v, sc = _check(tmp_path, sprayed="no", barrier="did_not_understand")
    assert any(k == "advisory_not_understood" for k, _ in _alerts(v))


def test_an_unknown_barrier_is_saved_as_other():
    assert "other" in BARRIERS and "input_unavailable" in BARRIERS
    outcome, action = classify(AttemptStatus.ANSWERED, heard(acknowledged="", sprayed="no", barrier="festival"), "spray_check")
    assert outcome == FOLLOW_UP and "other" in action


def test_advisory_not_understood_notifies_a_person(tmp_path):
    v, dial, _ = setup(tmp_path, out=heard(procured="yes", acknowledged="no", understood="no"), env=NOW)
    v.handle_event(*ev())
    assert any(k == "advisory_not_understood" for k, _ in _alerts(v))
    assert not [c for c in v.calls() if c["event_type"] == "spray_check"]


def test_understood_advisory_notifies_nobody(tmp_path):
    v, dial, _ = setup(tmp_path, out=heard(procured="yes", understood="yes"), env=NOW)
    v.handle_event(*ev())
    assert not _alerts(v)
