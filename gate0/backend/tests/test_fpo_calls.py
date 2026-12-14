"""ACK-118 (FPO trigger and call) and the procurement check of the advisory call (ACK-83 part), agreed 8 Dec 2026:
- Approve advisory -> the FPO is told (Trust AI) and Agrythm Connect waits for the FPO until the next morning (09:00).
- (A) The FPO presses "Products ready" (bill_ready event, with the bill) -> a short call to the farmer: products ready,
  the bill, pickup or delivery; the farmer says when he will collect, and the advisory call is planned for then.
- (B) No FPO action by the next morning (FPO is optional, Sai 8 Dec) -> the advisory call goes anyway.
- The advisory call always asks first whether the farmer has the products (guardrail GR-07). No -> it asks when, and
  calls again then (GR-09); after 3 "not yet" a person is asked to help (GR-10). Yes -> the advisory is read (GR-08)."""
import json
from datetime import datetime, timedelta

from test_visit_calls import A, IST, SECRET, T0, Clock, Dial, FakeTrustAI, context, make, sign
from weathercall.visits import COMPLETED, ESCALATION, FOLLOW_UP

FPO = {"GATE0_ADVISORY_FPO_WAIT": "morning"}
NEXT_9 = "2026-12-03T08:00:00+05:30"   # the call window opens at 08:00 (user, 9 Dec 2026)
RX = dict(prescription_id="RX-1", prescription_status="approved", prescription_text="1. Mancozeb 75% WP; 2.5 g per litre")


def ev(**over):
    e = {"event_id": "EV-RX", "type": "prescription_approved", "occurred_at": T0.isoformat(), "farmer_id": "TA-F001",
         "cycle_id": "TA-C001", "prescription_id": "RX-1", "visit_id": "", "agronomist_name": "Chetan Dabke", **over}
    body = json.dumps(e).encode()
    return body, sign(SECRET, body)


def bill(**over):
    return ev(**{"event_id": "EV-BILL", "type": "bill_ready", "bill_amount": "1250", "fulfilment": "pickup",
                 "ready_on": "2026-12-02", "fpo_name": "Hanumanth", **over})


def setup(tmp_path, out=None, env=None, at=T0):
    clock, dial = Clock(at), Dial(out=out)
    v = make(tmp_path, dial, FakeTrustAI(context(**RX)), now=clock, env={**FPO, **(env or {})})
    return v, dial, clock


def row(v, event_id):
    return next(c for c in v.calls() if c["event_id"] == event_id)


def heard(**out):
    return {"call_summary": "ok", "acknowledged": "yes", "farmer_issue": "", "callback_time": "", **out}


# ---- the wait for the FPO ------------------------------------------------------------------------------------------------
def test_an_approved_advisory_waits_for_the_fpo_until_next_morning(tmp_path):
    v, dial, clock = setup(tmp_path)
    v.handle_event(*ev())
    r = row(v, "EV-RX")
    assert dial.placed == [] and r["status"] == "waiting" and r["next_try_at"] == NEXT_9 and "FPO" in r["next_action"]


def test_without_the_fpo_the_advisory_call_goes_next_morning(tmp_path):
    v, dial, clock = setup(tmp_path, out=heard(procured="yes"))
    v.handle_event(*ev())
    clock.at = datetime.fromisoformat(NEXT_9)
    v.run_due_retries()
    assert [p[2]["call_type"] for p in dial.placed] == ["prescription"] and row(v, "EV-RX")["status"] == "completed"


def test_the_call_button_reads_the_advisory_at_once(tmp_path):
    v, dial, _ = setup(tmp_path, out=heard(procured="yes"))
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1", "Chetan Dabke")
    assert len(dial.placed) == 1


# ---- (A) the FPO marks the products ready ----------------------------------------------------------------------------------
def test_products_ready_calls_the_farmer_with_the_bill(tmp_path):
    v, dial, _ = setup(tmp_path, out=heard(procure_date=""))
    v.handle_event(*ev())
    assert v.handle_event(*bill())[0] == 202
    assert len(dial.placed) == 1
    sent = dial.placed[0][2]
    assert sent["call_type"] == "fpo_ready" and sent["bill_amount"] == "1250"
    assert "collect" in sent["fulfilment_text"].lower() and "Mancozeb" in sent["prescription_text"]
    assert "2026" not in sent["fulfilment_text"]          # never a date: the FPO's ready_on is not a promise (9 Dec 2026)
    assert set(sent) - {"_opening"} == {"farmer_name", "agronomist_name", "crop_name", "village_name", "call_type", "now_text",
                         "prescription_text", "bill_amount", "fulfilment_text"}
    r = row(v, "EV-BILL")
    assert r["status"] == "completed" and r["outcome"] == COMPLETED and "1250" in json.dumps(r["packet"])


def test_the_farmers_collection_time_moves_the_advisory_call_to_then(tmp_path):
    v, dial, clock = setup(tmp_path, out=heard(procure_date="2026-12-02 16:30"))
    v.handle_event(*ev())
    v.handle_event(*bill())
    adv = row(v, "EV-RX")
    assert adv["status"] == "waiting" and adv["next_try_at"] == "2026-12-02T16:30:00+05:30"
    dial.out = heard(procured="yes")
    clock.at = datetime(2026, 12, 2, 16, 30, tzinfo=IST)
    v.run_due_retries()
    assert [p[2]["call_type"] for p in dial.placed] == ["fpo_ready", "prescription"]


def test_products_ready_late_in_the_evening_calls_at_08_00(tmp_path):
    late = datetime(2026, 12, 2, 20, 30, tzinfo=IST)
    v, dial, clock = setup(tmp_path, at=late)
    v.handle_event(*bill())
    assert dial.placed == [] and row(v, "EV-BILL")["next_try_at"] == NEXT_9
    clock.at = datetime.fromisoformat(NEXT_9)
    v.run_due_retries()
    assert len(dial.placed) == 1


def test_products_ready_needs_the_bill_amount(tmp_path):
    v, _, _ = setup(tmp_path)
    assert v.handle_event(*bill(bill_amount=""))[0] == 400
    assert v.handle_event(*bill())[0] == 202 and v.handle_event(*bill())[0] == 200     # sent twice: one call


def test_products_ready_for_a_prescription_that_is_not_current_is_skipped(tmp_path):
    v, dial, _ = setup(tmp_path)
    v.handle_event(*bill(prescription_id="RX-OLD"))
    assert dial.placed == [] and row(v, "EV-BILL")["status"] == "skipped"


# ---- the procurement check in the advisory call ----------------------------------------------------------------------------
def test_not_procured_yet_means_no_advice_now_and_a_call_when_he_will_have_it(tmp_path):
    v, dial, clock = setup(tmp_path, out=heard(procured="no", procure_date="2026-12-04"), env={"GATE0_ADVISORY_FPO_WAIT": "0"})
    v.handle_event(*ev())
    r = row(v, "EV-RX")
    assert len(dial.placed) == 1 and r["status"] == "waiting" and r["outcome"] == FOLLOW_UP
    assert r["next_try_at"] == "2026-12-04T08:00:00+05:30" and "not got the products" in r["next_action"]
    dial.out = heard(procured="yes")
    clock.at = datetime(2026, 12, 4, 9, 0, tzinfo=IST)
    v.run_due_retries()
    assert len(dial.placed) == 2 and row(v, "EV-RX")["status"] == "completed"


def test_not_procured_without_a_date_is_asked_again_next_morning(tmp_path):
    v, _, _ = setup(tmp_path, out=heard(procured="no", procure_date=""), env={"GATE0_ADVISORY_FPO_WAIT": "0"})
    v.handle_event(*ev())
    assert row(v, "EV-RX")["next_try_at"] == NEXT_9


def test_after_three_not_yet_a_person_is_asked_to_help(tmp_path):
    v, dial, clock = setup(tmp_path, out=heard(procured="no", procure_date=""), env={"GATE0_ADVISORY_FPO_WAIT": "0"})
    v.handle_event(*ev())
    for day in (3, 4):
        clock.at = datetime(2026, 12, day, 9, 0, tzinfo=IST)
        v.run_due_retries()
    r = row(v, "EV-RX")
    assert len(dial.placed) == 3 and r["status"] == "failed" and r["outcome"] == ESCALATION
    assert "3" in r["next_action"] and v.state_store.get_case("EV-RX")["call_state"] == "S12"
    assert "products" in v._service.alerts()[0]["text"]
    clock.at = datetime(2026, 12, 5, 9, 0, tzinfo=IST)
    v.run_due_retries()
    assert len(dial.placed) == 3                                       # no more calls


def test_procured_reads_the_advisory_as_before(tmp_path):
    v, dial, _ = setup(tmp_path, out=heard(procured="yes"), env={"GATE0_ADVISORY_FPO_WAIT": "0"})
    v.handle_event(*ev())
    r = row(v, "EV-RX")
    assert len(dial.placed) == 1 and r["status"] == "completed" and r["outcome"] == COMPLETED


def test_an_unanswered_advisory_call_is_retried_by_the_usual_rules(tmp_path):
    clock, dial = Clock(), Dial(status=A.NO_ANSWER)
    v = make(tmp_path, dial, FakeTrustAI(context(**RX)), now=clock, env={"GATE0_ADVISORY_FPO_WAIT": "0"})
    v.handle_event(*ev())
    assert row(v, "EV-RX")["status"] == "retrying"
    assert row(v, "EV-RX")["next_try_at"] == (T0 + timedelta(minutes=30)).isoformat(timespec="seconds")


def test_the_call_window_is_a_setting(tmp_path):
    late = datetime(2026, 12, 2, 19, 0, tzinfo=IST)
    v, dial, _ = setup(tmp_path, at=late, env={"GATE0_CALL_WINDOW": "06:00-21:00"})
    v.handle_event(*bill())
    assert len(dial.placed) == 1                                          # 19:00 is inside 06:00 to 21:00
    from weathercall.visits import call_window
    assert call_window("bad") == call_window("") == call_window("18:00-09:00") == call_window(None)


def test_products_ready_without_a_time_moves_the_advisory_to_next_morning_not_minutes_later(tmp_path):
    """Seen in the 8 Dec demo: the FPO pressed Products ready during the wait, the farmer gave no time, and the advisory
    call went a few minutes after the products-ready call. Now it waits for the next morning, as the agent says."""
    v, dial, clock = setup(tmp_path, out=heard(procure_date=""), env={"GATE0_ADVISORY_FPO_WAIT": "0.05"})
    v.handle_event(*ev())
    v.handle_event(*bill())
    assert [p[2]["call_type"] for p in dial.placed] == ["fpo_ready"]
    assert row(v, "EV-RX")["next_try_at"] == NEXT_9
    clock.at = T0 + timedelta(minutes=10)
    v.run_due_retries()
    assert [p[2]["call_type"] for p in dial.placed] == ["fpo_ready"]
