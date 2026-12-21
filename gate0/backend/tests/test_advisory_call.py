"""ACK-83, the advisory call (user, 9 Dec 2026):
- The FPO may never press Products ready, so an approved advisory waits a fixed 12 hours (a setting; 24 at first,
  12 since 9 Dec: in practice the next morning at 09:00), then Agrythm
  Connect calls the farmer itself. The call checks the products first (ACK-118); with them, it reads the steps.
- After the steps the agent asks whether the farmer understood, explains once more if not, and asks again. No repeat-back
  of the plan. Saved as understood, understood after one repeat, or not understood (= Follow-up Required, no automatic
  call again: a person explains)."""
from datetime import datetime

from test_fpo_calls import ev, heard, row, setup
from test_visit_calls import IST
from weathercall.server import visit_call_rows
from weathercall.visits import COMPLETED, FOLLOW_UP, classify
from weathercall.contracts import AttemptStatus

# T+1 rule (MoM 13 Dec 2026): approved 2 Dec 11:30 (day T) -> FPO bill by 3 Dec 21:00 -> no bill: call 4 Dec 08:00
NEXT_MORNING = datetime(2026, 12, 4, 8, 0, tzinfo=IST)


# ---- the fixed wait --------------------------------------------------------------------------------------------------------
def test_an_approved_advisory_waits_for_the_fpo_until_9_pm_next_day_then_calls_at_8_am(tmp_path):
    v, dial, clock = setup(tmp_path, out=heard(procured="yes", understood="yes"), env={"GATE0_ADVISORY_FPO_WAIT": ""})
    v.handle_event(*ev())
    r = row(v, "EV-RX")
    assert dial.placed == [] and r["status"] == "waiting" and r["next_try_at"] == NEXT_MORNING.isoformat()
    assert deadline(v) == "2026-12-03T21:00:00+05:30" and "03 Dec 21:00" in r["next_action"]
    clock.at = NEXT_MORNING
    v.run_due_retries()
    assert [p[2]["call_type"] for p in dial.placed] == ["prescription"]     # no FPO: the farmer is called anyway


def test_approved_after_6_pm_counts_from_the_next_day(tmp_path):
    late = datetime(2026, 12, 2, 19, 0, tzinfo=IST)                        # after 18:00: T is 3 Dec
    v, dial, _ = setup(tmp_path, env={"GATE0_ADVISORY_FPO_WAIT": ""}, at=late)
    v.handle_event(*ev())
    r = row(v, "EV-RX")
    assert deadline(v) == "2026-12-04T21:00:00+05:30" and r["next_try_at"] == "2026-12-05T08:00:00+05:30"


def deadline(v, event_id="EV-RX"):
    return v.db.execute("SELECT fpo_deadline FROM visit_calls WHERE event_id=?", (event_id,)).fetchone()[0]


def test_the_wait_is_still_a_setting(tmp_path):
    v, dial, _ = setup(tmp_path, env={"GATE0_ADVISORY_FPO_WAIT": "24"})
    v.handle_event(*ev())
    assert row(v, "EV-RX")["next_try_at"] == "2026-12-03T11:30:00+05:30"


# ---- did the farmer understand ---------------------------------------------------------------------------------------------
def test_understood_is_completed():
    assert classify(AttemptStatus.ANSWERED, heard(understood="yes"), "prescription")[0] == COMPLETED
    outcome, action = classify(AttemptStatus.ANSWERED, heard(understood="after_repeat"), "prescription")
    assert outcome == COMPLETED and "one more explanation" in action


def test_not_understood_is_follow_up_required_even_if_the_farmer_said_okay():
    outcome, action = classify(AttemptStatus.ANSWERED, heard(understood="no"), "prescription")
    assert outcome == FOLLOW_UP and "did not understand" in action


def test_a_farmer_report_still_goes_first():
    assert classify(AttemptStatus.ANSWERED, heard(understood="yes", farmer_issue="leaves yellow"), "prescription")[0] != COMPLETED


def _called(tmp_path, out):
    v, dial, _ = setup(tmp_path, out=out)
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1", "Chetan Dabke")
    return v, dial


def test_the_result_is_saved_and_shown_on_the_call(tmp_path):
    v, _ = _called(tmp_path, heard(procured="yes", understood="after_repeat"))
    calls = v.calls()
    c = next(c for c in calls if c["event_type"] == "prescription_approved" or c.get("understood"))
    assert c["understood"] == "after_repeat" and c["outcome"] == COMPLETED
    [shown] = [r for r in visit_call_rows([c], []) if r["call_id"] == c["event_id"]]
    assert shown["understood"] == "Understood after one repeat"


def test_not_understood_is_not_called_again_automatically(tmp_path):
    v, dial = _called(tmp_path, heard(procured="yes", acknowledged="no", understood="no"))
    c = v.calls()[0]
    assert c["outcome"] == FOLLOW_UP and c["status"] == "completed" and not c.get("next_try_at")
    assert len(dial.placed) == 1


def test_an_unknown_answer_is_not_saved(tmp_path):
    v, _ = _called(tmp_path, heard(procured="yes", understood="maybe"))
    assert v.calls()[0]["understood"] == ""


def test_the_simulated_advisory_call_asks_whether_the_farmer_understood():
    from weathercall.adapters.dialers import MockVisitDialler
    d = MockVisitDialler()
    res = d.place("", "English", {"call_type": "prescription", "farmer_name": "Ravi", "agronomist_name": "Chetan Dabke",
                                  "crop_name": "Ginger", "prescription_text": "1. Mancozeb 75% WP; 2.5 g per litre"})
    out = d.outputs(res.provider_call_id)
    said = " ".join(t["text"] for t in out["transcript"])
    assert out["understood"] == "yes" and "Did you understand them?" in said and "say back" not in said.lower()


def test_a_visit_call_still_waiting_does_not_let_the_advisory_skip_the_fpo(tmp_path):
    """Visit done, then the advisory approved before the visit call went (user, 13 Dec 2026): the visit call is dropped
    (the advisory call covers the visit) and the advisory still waits for the FPO; nobody is rung at once."""
    v, dial, clock = setup(tmp_path, out=heard(procured="yes", understood="yes"),
                           env={"GATE0_ADVISORY_FPO_WAIT": "", "GATE0_VISIT_CALL_DELAY_HOURS": "4"})
    v.handle_event(*ev(event_id="EV-VISIT", type="visit_completed", visit_id="V-1", prescription_id=""))
    assert dial.placed == [] and row(v, "EV-VISIT")["status"] == "waiting"
    v.handle_event(*ev())
    assert dial.placed == []                                                 # not at once
    assert row(v, "EV-VISIT")["status"] == "skipped"
    r = row(v, "EV-RX")
    assert r["status"] == "waiting" and r["next_try_at"] == NEXT_MORNING.isoformat()
    clock.at = NEXT_MORNING
    v.run_due_retries()
    assert [p[2]["call_type"] for p in dial.placed] == ["prescription"]     # no FPO by then: the farmer is called
