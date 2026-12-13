"""Call Logs rows for the Trust AI calls (user, 9 Dec 2026): a call still waiting has no outcome (it is not
'Unresolved'), and the visit call that was not needed because the advisory came first is left out."""
from weathercall.server import visit_call_rows
from weathercall.visits import ADVISORY_FIRST


def row(**over):
    return {"event_id": "EV-1", "farmer_id": "F-1", "event_type": "visit_completed", "status": "completed",
            "outcome": "Completed", "received_at": "2026-12-09T09:00:00+05:30", **over}


def test_a_queued_call_has_no_outcome():
    for st in ("waiting", "retrying", "received", "calling"):
        [r] = visit_call_rows([row(status=st, outcome="Unresolved", next_action="calling at 09 Dec 12:00")], [])
        assert r["outcome"] == "", st


def test_a_waiting_callback_keeps_its_follow_up():
    [r] = visit_call_rows([row(status="waiting", outcome="Follow-up Required")], [])
    assert r["outcome"] == "Follow-up Required"


def test_the_visit_call_skipped_because_the_advisory_came_first_is_not_listed():
    rows = visit_call_rows([row(status="skipped", outcome="Unresolved", next_action=ADVISORY_FIRST),
                            row(event_id="EV-2", status="skipped", outcome="Unresolved",
                                next_action="No call: the farmer has not given consent")], [])
    assert [r["call_id"] for r in rows] == ["EV-2"]          # other skips are still shown, with their reason


def test_a_finished_call_keeps_its_outcome():
    [r] = visit_call_rows([row(outcome="Unresolved", status="no_answer")], [])
    assert r["outcome"] == "Unresolved"
