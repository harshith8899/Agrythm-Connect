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


# -- one log per call, not one per item (user, 18 Dec 2026) --------------------------------------------------------------
WHO = [{"farmer_id": f, "name": n, "phone": p} for f, n, p in (
    ("F-1", "Asha", "******1111"), ("F-2", "Asha", "******1111"), ("F-3", "Bala", "******1111"))]
HELD = {"status": "waiting", "outcome": "Unresolved", "waited": "evening", "next_try_at": "2026-12-19T19:00:00+05:30",
        "next_action": "Calling at 19 Dec 19:00"}


def test_a_queued_visit_and_advisory_of_one_farmer_are_one_log():
    rows = visit_call_rows([row(event_id="V1", **HELD), row(event_id="A1", event_type="prescription_approved", **HELD),
                            row(event_id="V2", farmer_id="F-2", **HELD),                     # her second plot
                            row(event_id="V3", farmer_id="F-3", **HELD)], WHO)               # same last digits, other name
    assert sorted((r["farmer_name"], r["call_type"]) for r in rows) == [
        ("Asha", "Observation + Advisory call"), ("Bala", "Observation call")]
    both = next(r for r in rows if r["farmer_name"] == "Asha")
    assert both["call_id"] == "A1" and sorted(both["event_ids"]) == ["A1", "V1", "V2"]
    assert sorted(both["farmer_ids"]) == ["F-1", "F-2"]


def test_the_name_says_what_the_call_covers():
    adv = row(event_id="A1", event_type="prescription_approved", **HELD)
    assert visit_call_rows([adv], WHO)[0]["call_type"] == "Advisory call"
    three = [row(event_id="V1", **HELD), adv, row(event_id="B1", event_type="bill_ready", **HELD)]
    [r] = visit_call_rows(three, WHO)
    assert r["call_type"] == "Observation + Advisory + Products-ready call"


def test_it_stays_one_log_while_ringing_retrying_and_when_done():
    lead = dict(event_id="A1", event_type="prescription_approved", waited="evening")
    told = row(event_id="V2", farmer_id="F-2", waited="evening", status="waiting", outcome="Unresolved",
               next_action="In the evening call with the farmer's other plots (A1)")
    skipped = row(event_id="V1", waited="evening", status="skipped", outcome="Unresolved", next_action=ADVISORY_FIRST)
    for st, shown in (("calling", "In Call"), ("retrying", "Retrying"), ("completed", "Completed")):
        [r] = visit_call_rows([row(**lead, status=st, outcome="Completed" if st == "completed" else "Unresolved"),
                               told, skipped], WHO)
        assert (r["call_id"], r["status"], r["call_type"]) == ("A1", shown, "Observation + Advisory call")
    done = {**told, "status": "completed", "next_action": "Told in the evening call with the farmer's other plots (A1)"}
    assert len(visit_call_rows([row(**lead), done], WHO)) == 1


def test_calls_at_different_times_stay_separate_logs():
    rows = visit_call_rows([row(event_id="V1"), row(event_id="A1", event_type="prescription_approved")], WHO)
    assert len(rows) == 2                                     # not held for one time: two calls were really made
