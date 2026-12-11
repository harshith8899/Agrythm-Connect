"""ACK-114, the incoming call (user, 10 Dec 2026): the advisory agent answers every call to the Agrythm Connect number.
- A farmer whose advisory call was placed in the last 7 days (missed, waiting for a retry or finished) hears the newest
  approved advisory, with the same understanding check; a replaced advisory is never read out.
- After he heard it, the calls still waiting to read it are cancelled and the after-spray check is planned.
- The call is listed as Incoming, linked to the advisory, with one of the four outcomes.
- Anything outside our limits is escalated to a person; a weather-only call stays a weather call."""
import json
from datetime import timedelta, timezone

from test_callback_in import Dial as LineDial, make as make_line, rings, T0 as LINE_T0
from test_fpo_calls import RX, ev, heard, row, setup
from test_visit_calls import Dial as VisitDial, FakeTrustAI, SECRET, context
from weathercall.contracts import AttemptStatus, ProviderCallResult
from weathercall.inbound_openings import inbound_opening
from weathercall.visits import COMPLETED, ESCALATION, FOLLOW_UP, INBOUND, VisitCalls, classify

A = AttemptStatus
LINE = {"GATE0_ADVISORY_FPO_WAIT": "0", "SARVAM_INBOUND_ADVISORY": "on"}


def _missed(tmp_path):
    """An advisory call that was not picked up: a retry is waiting."""
    v, dial, clock = setup(tmp_path, out=heard(procured="yes"), env=LINE)
    dial.status = A.NO_ANSWER
    v.handle_event(*ev())
    return v, dial, clock


def _pending(v, event_id="EV-RX"):
    with v.lock:
        return [r[0] for r in v.db.execute("SELECT error FROM visit_retries WHERE event_id=? AND status='pending'", (event_id,))]


def _rang(**out):
    return ProviderCallResult(A.ANSWERED, provider_call_id="20261202/abc-in-1", duration_s=95), {"call_summary": "s", **out}


# ---- what the line offers ---------------------------------------------------------------------------------------------
def test_a_farmer_with_a_missed_advisory_call_is_offered_the_advisory(tmp_path):
    v, _, _ = _missed(tmp_path)
    assert _pending(v)                                     # the retry is still waiting
    variables, rx = v.inbound_entry("TA-F001")
    assert rx == "EV-RX" and variables["call_type"] == INBOUND and variables["identity_check"] == "yes"
    assert "Mancozeb" in variables["prescription_text"] and variables["agronomist_name"] == "Chetan Dabke"


def test_an_advisory_older_than_7_days_is_not_offered(tmp_path):
    v, _, clock = _missed(tmp_path)
    clock.at += timedelta(days=8)
    variables, rx = v.inbound_entry("TA-F001")
    assert rx == "" and variables["prescription_text"] == "" and variables["call_type"] == INBOUND


def test_a_replaced_advisory_is_never_read_only_the_newest(tmp_path):
    v, dial, clock = _missed(tmp_path)
    v.trust_ai.ctx = {**v.trust_ai.ctx, "prescription_id": "RX-2", "prescription_text": "1. Copper oxychloride 50% WP; 3 g per litre"}
    clock.at += timedelta(hours=2)
    v.handle_event(*ev(event_id="EV-RX2", prescription_id="RX-2"))
    variables, rx = v.inbound_entry("TA-F001")
    assert rx == "EV-RX2" and "Copper" in variables["prescription_text"] and "Mancozeb" not in variables["prescription_text"]


def test_the_line_greets_every_registered_caller_and_asks_who_is_speaking():
    assert inbound_opening("completed", "English", "Ramu", general=True) == \
        "Namaste, thank you for calling Agrythm. Am I speaking with Ramu?"
    assert "thank you for calling" in inbound_opening("missed|rx:EV-1", "English", "Ramu", general=True)
    assert "register" in inbound_opening("unregistered", "English", "", general=True)
    assert "already shared" in inbound_opening("completed", "English", "Ramu")        # the weather agent's line: unchanged


# ---- after the farmer rang ---------------------------------------------------------------------------------------------
def test_heard_and_understood_cancels_the_waiting_calls_and_plans_the_check(tmp_path):
    v, _, _ = _missed(tmp_path)
    res, out = _rang(procured="yes", understood="yes", planned_spray_at="tomorrow evening")
    in_id = v.on_inbound("TA-F001", "missed|rx:EV-RX", res, out)
    r = row(v, in_id)
    assert in_id.startswith("IN-") and r["event_type"] == "inbound_call" and r["outcome"] == COMPLETED
    with v.lock:
        details = v.db.execute("SELECT details FROM visit_calls WHERE event_id=?", (in_id,)).fetchone()[0]
    assert json.loads(details)["advisory_event"] == "EV-RX"                          # linked to the advisory
    assert "cancelled" in r["next_action"] and "after-spray check" in r["next_action"]
    assert _pending(v) == [] and row(v, "EV-RX")["status"] == "completed" and row(v, "EV-RX")["understood"] == "yes"
    assert _pending(v, "SC-EV-RX") and r["spray"]["planned_spray_at"] == "tomorrow evening"


def test_the_same_incoming_call_is_brought_in_once(tmp_path):
    v, _, _ = _missed(tmp_path)
    res, out = _rang(procured="yes", understood="yes")
    assert v.on_inbound("TA-F001", "missed|rx:EV-RX", res, out) == v.on_inbound("TA-F001", "missed|rx:EV-RX", res, out)
    assert len([c for c in v.calls() if c["event_type"] == "inbound_call"]) == 1


def test_not_understood_on_the_line_tells_a_person(tmp_path):
    v, _, _ = _missed(tmp_path)
    res, out = _rang(procured="yes", understood="no")
    r = row(v, v.on_inbound("TA-F001", "missed|rx:EV-RX", res, out))
    assert r["outcome"] == FOLLOW_UP and any(a["kind"] == "advisory_not_understood" for a in v._service.alerts())


def test_no_products_yet_on_the_line_keeps_the_products_check(tmp_path):
    v, _, _ = _missed(tmp_path)
    res, out = _rang(procured="no", procure_date="tomorrow")
    r = row(v, v.on_inbound("TA-F001", "missed|rx:EV-RX", res, out))
    assert r["outcome"] == FOLLOW_UP and _pending(v) == ["procurement_follow_up"]


def test_a_question_outside_our_limits_goes_to_a_person(tmp_path):
    v, _, _ = _missed(tmp_path)
    res, out = _rang(farmer_issue="asks about a loan for a new pump")
    r = row(v, v.on_inbound("TA-F001", "missed|rx:EV-RX", res, out))
    assert r["outcome"] == ESCALATION and r["call_state"] == "S12"
    assert any(a["kind"] == "incoming_escalation" and "loan" in a["text"] for a in v._service.alerts())
    assert _pending(v)                                     # he did not hear the advisory: its call still goes


def test_a_weather_only_call_is_not_listed_as_an_advisory_call(tmp_path):
    v, _, _ = _missed(tmp_path)
    res, out = _rang(understood_weather="yes")
    assert v.on_inbound("TA-F001", "missed|rx:EV-RX", res, out) == ""
    assert not [c for c in v.calls() if c["event_type"] == "inbound_call"]


def test_the_incoming_outcomes_are_the_four_standard_ones():
    assert classify(A.ANSWERED, {"call_summary": "s"}, INBOUND)[0] == COMPLETED
    assert classify(A.ANSWERED, {"understood": "after_repeat"}, INBOUND)[0] == COMPLETED
    assert classify(A.ANSWERED, {"callback_time": "17:00"}, INBOUND)[0] == FOLLOW_UP


# ---- the whole path: roster, a ring, the result ------------------------------------------------------------------------
def test_the_line_is_told_the_advisory_and_a_ring_back_is_brought_in(tmp_path):
    line = LineDial(status=A.NO_ANSWER)
    s, _ = make_line(tmp_path, line)
    visit_dial = VisitDial(status=A.NO_ANSWER)
    v = VisitCalls(s, env={"TRUST_AI_WEBHOOK_SECRET": SECRET, "GATE0_VISIT_CALL_DELAY_HOURS": "0", **LINE},
                   dialler=visit_dial, trust_ai=FakeTrustAI(context(farmer_id="F1", phone="9876543210", **RX)),
                   background=False)
    v.handle_event(*ev(farmer_id="F1"))
    entry = line.pushed("F1")
    assert entry["state"] == "not_called|rx:EV-RX" and "Mancozeb" in entry["variables"]["prescription_text"]
    assert entry["variables"]["call_type"] == INBOUND and "Agrythm को फ़ोन करने के लिए धन्यवाद" in entry["opening"]
    s._refresh_inbound(force=True)                         # the daily full list
    assert line.pushed("F2")["variables"]["prescription_text"] == ""       # weather only: blank advisory columns
    assert line.pushed("F1")["state"] == "not_called|rx:EV-RX"
    line.inbound_out = {"call_summary": "s", "understood_weather": "", "stop_calls_requested": "no", "callback_time": "",
                        "procured": "yes", "understood": "yes"}
    rings(line)
    s.sync_inbound(LINE_T0 + timedelta(minutes=20))
    incoming = [c for c in v.calls() if c["event_type"] == "inbound_call"]
    assert len(incoming) == 1 and incoming[0]["outcome"] == COMPLETED and _pending(v) == []


def test_a_farmer_who_already_heard_todays_weather_is_not_sent_the_figures_again(tmp_path):
    line = LineDial()
    s, _ = make_line(tmp_path, line)
    VisitCalls(s, env={"TRUST_AI_WEBHOOK_SECRET": SECRET, **LINE}, dialler=VisitDial(),
               trust_ai=FakeTrustAI(context(farmer_id="F1", **RX)), background=False)
    s._caller_state = lambda fid, day: ("completed", "We already gave this farmer today's weather.")
    s._refresh_inbound(["F1"], force=True)
    v = line.pushed("F1")["variables"]
    assert v["temp_max_c"] == "" and v["rain_chance_pct"] == "" and "already gave" in v["callback_context"]


def test_an_incoming_call_is_listed_at_its_indian_time(tmp_path):
    v, _, clock = _missed(tmp_path)
    res, out = _rang(understood="yes", procured="yes")
    in_id = v.on_inbound("TA-F001", "missed|rx:EV-RX", res, out, clock.at.astimezone(timezone.utc))
    with v.lock:
        at = v.db.execute("SELECT received_at FROM visit_calls WHERE event_id=?", (in_id,)).fetchone()[0]
    assert at == clock.at.isoformat(timespec="seconds")
