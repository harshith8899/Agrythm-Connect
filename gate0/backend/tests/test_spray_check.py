"""The after-spray check call (user, 10 Dec 2026, guardrail GR-11): once the farmer has heard and understood the advisory
steps, Agrythm Connect calls him again the next morning, at the start of the call window (08:00), to ask whether he
sprayed and how the crop looks. Never a fixed 2 or 3 hours after spraying. It is planned by Agrythm Connect itself, not
sent by Trust AI, and made once per advisory."""
from datetime import datetime, timedelta

from test_fpo_calls import ev, heard, row, setup
from test_visit_calls import IST, T0
from weathercall.adapters.dialers import ScenarioVisitDialler, simulated_transcript
from weathercall.call_openings import call_opening
from weathercall.contracts import AttemptStatus
from weathercall.visits import COMPLETED, ESCALATION, FOLLOW_UP, classify

NOW_ADVISORY = {"GATE0_ADVISORY_FPO_WAIT": "0"}             # the advisory call goes at once (T0, 2 Dec 11:30)
NEXT_8 = datetime(2026, 12, 3, 8, 0, tzinfo=IST)


def _advisory(tmp_path, **out):
    v, dial, clock = setup(tmp_path, out=heard(procured="yes", **out), env=NOW_ADVISORY)
    v.handle_event(*ev())
    return v, dial, clock


def test_an_understood_advisory_plans_the_spray_check_six_hours_later(tmp_path):
    v, dial, _ = _advisory(tmp_path, understood="yes")
    sc = row(v, "SC-EV-RX")
    assert sc["event_type"] == "spray_check" and sc["status"] == "waiting"
    assert sc["next_try_at"] == (T0 + timedelta(hours=6)).isoformat()
    assert "after-spray check" in row(v, "EV-RX")["next_action"]
    assert [p[2]["call_type"] for p in dial.placed] == ["prescription"]


def test_understood_after_one_repeat_also_gets_the_check(tmp_path):
    v, _, _ = _advisory(tmp_path, understood="after_repeat")
    assert row(v, "SC-EV-RX")["status"] == "waiting"


def test_no_check_when_the_farmer_did_not_understand_or_has_no_products(tmp_path):
    v, _, _ = _advisory(tmp_path, understood="no")
    assert not [c for c in v.calls() if c["event_type"] == "spray_check"]
    (tmp_path / "b").mkdir()
    v2, dial2, clock2 = setup(tmp_path / "b", out=heard(procured="no", procure_date=""), env=NOW_ADVISORY)
    v2.handle_event(*ev())
    assert not [c for c in v2.calls() if c["event_type"] == "spray_check"]


def test_the_check_call_goes_at_08_00_with_the_advisory_and_its_own_opening(tmp_path):
    v, dial, clock = _advisory(tmp_path, understood="yes")
    dial.out = heard(sprayed="yes", acknowledged="")
    clock.at = NEXT_8
    v.run_due_retries()
    sent = dial.placed[-1][2]
    assert sent["call_type"] == "spray_check" and "Mancozeb" in sent["prescription_text"]
    sc = row(v, "SC-EV-RX")
    assert sc["status"] == "completed" and sc["outcome"] == COMPLETED and "sprayed" in sc["next_action"]


def test_the_check_is_planned_only_once(tmp_path):
    v, dial, clock = _advisory(tmp_path, understood="yes")
    v.process("EV-RX")                                        # the advisory processed again
    assert len([c for c in v.calls() if c["event_type"] == "spray_check"]) == 1


def test_trust_ai_cannot_send_a_spray_check_event(tmp_path):
    v, _, _ = setup(tmp_path, env=NOW_ADVISORY)
    code, body = v.handle_event(*ev(type="spray_check", event_id="EV-SC"))
    assert code == 422


def test_spray_check_results():
    assert classify(AttemptStatus.ANSWERED, heard(acknowledged="", sprayed="yes"), "spray_check")[0] == COMPLETED
    outcome, action = classify(AttemptStatus.ANSWERED, heard(acknowledged="", sprayed="no"), "spray_check")
    assert outcome == FOLLOW_UP and "not sprayed" in action
    assert classify(AttemptStatus.ANSWERED, heard(sprayed="yes", farmer_issue="leaves burnt"), "spray_check")[0] == ESCALATION


def test_the_opening_names_the_check():
    text = call_opening("spray_check", "English", "Ramu", "Chetan Dabke", "Ginger", False)
    assert "spraying" in text and text.endswith("Do you have a few minutes?")


def test_simulated_spray_check():
    turns = simulated_transcript({"call_type": "spray_check", "farmer_name": "Ramu", "crop_name": "Ginger",
                                  "agronomist_name": "Chetan Dabke", "identity_check": "no",
                                  "prescription_text": "1. Mancozeb 75% WP; 2.5 g per litre"})
    text = " ".join(t["text"] for t in turns)
    assert "spray" in text.lower() and "(simulated call)" in text
    d = ScenarioVisitDialler("completed")
    res = d.place("", "English", {"call_type": "spray_check"})
    assert d.outputs(res.provider_call_id)["sprayed"] == "yes"
