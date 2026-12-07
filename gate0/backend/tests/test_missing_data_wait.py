"""ACK-79 after the Sprint 1 review (Sai, 7 Dec 2026; user, 7 Dec 2026):
- the visit acknowledgement call goes only when the visit has observations: calling just to say "we visited" tells the
  farmer nothing new;
- missing data does not loop for ever: it is checked again every 30 minutes for up to 4 hours (from when the event came
  in), then a person is asked to look (Needs Attention). Missing observations after 4 hours simply mean no call.
- wrong data (no consent, wrong crop cycle, a visit too old) is still skipped at once."""
from datetime import timedelta

from test_visit_calls import A, T0, Clock, Dial, FakeTrustAI, context, event, make
from weathercall.visits import ESCALATION, UNRESOLVED


def _at(v, clock, minutes):
    clock.at = T0 + timedelta(minutes=minutes)
    v.run_due_retries()


def test_no_observations_means_no_call_yet_and_the_call_goes_once_they_are_recorded(tmp_path):
    clock, dial, trust = Clock(), Dial(), FakeTrustAI(context(observations=""))
    v = make(tmp_path, dial, trust, now=clock)
    v.handle_event(*event())
    row = v.calls()[0]
    assert dial.placed == [] and row["status"] == "waiting" and "observations" in row["next_action"]
    assert row["next_try_at"] == (T0 + timedelta(minutes=30)).isoformat(timespec="seconds")
    _at(v, clock, 30)
    assert dial.placed == []                                         # still none
    trust.ctx = context(observations="Leaf spots on the lower leaves")
    _at(v, clock, 60)
    assert len(dial.placed) == 1 and v.calls()[0]["status"] == "completed"
    assert v.calls()[0]["packet"]["observations"] == "Leaf spots on the lower leaves"


def test_no_observations_within_4_hours_means_no_acknowledgement_call_and_no_alarm(tmp_path):
    clock, dial, trust = Clock(), Dial(), FakeTrustAI(context(observations=""))
    v = make(tmp_path, dial, trust, now=clock)
    v.handle_event(*event())
    for m in range(30, 241, 30):
        _at(v, clock, m)
    row = v.calls()[0]
    assert dial.placed == [] and row["status"] == "skipped" and row["outcome"] == UNRESOLVED
    assert "no observations" in row["next_action"].lower() and row["next_try_at"] == ""
    assert trust.outcomes[-1]["status"] == "skipped"                 # Trust AI is told once, at the end
    assert len(trust.outcomes) == 1
    assert v.state_store.get_case("EV-1")["call_state"] == "S14"     # closed, not escalated


def test_trust_ai_down_is_checked_again_and_the_call_goes_when_it_is_back(tmp_path):
    clock, dial, trust = Clock(), Dial(), FakeTrustAI(fail="HTTP 502")
    v = make(tmp_path, dial, trust, now=clock)
    v.handle_event(*event())
    row = v.calls()[0]
    assert dial.placed == [] and row["status"] == "waiting" and "HTTP 502" in row["next_action"]
    trust.fail = None
    _at(v, clock, 30)
    assert len(dial.placed) == 1 and v.calls()[0]["status"] == "completed"


def test_data_still_missing_after_4_hours_goes_to_a_person(tmp_path):
    clock, dial, trust = Clock(), Dial(), FakeTrustAI(fail="HTTP 502")
    v = make(tmp_path, dial, trust, now=clock)
    v.handle_event(*event())
    for m in range(30, 241, 30):
        _at(v, clock, m)
    row = v.calls()[0]
    assert dial.placed == [] and row["status"] == "failed" and row["outcome"] == ESCALATION
    assert "4 hours" in row["next_action"] and "HTTP 502" in row["next_action"]
    assert v.state_store.get_case("EV-1")["call_state"] == "S12"     # awaiting a person


def test_a_missing_phone_waits_then_goes_to_a_person(tmp_path):
    clock, dial, trust = Clock(), Dial(), FakeTrustAI(context(phone=""))
    v = make(tmp_path, dial, trust, now=clock)
    v.handle_event(*event())
    assert v.calls()[0]["status"] == "waiting"
    for m in range(30, 241, 30):
        _at(v, clock, m)
    row = v.calls()[0]
    assert dial.placed == [] and row["outcome"] == ESCALATION and "No phone number" in row["next_action"]
    assert "9876543210" not in str(row)


def test_wrong_data_is_still_skipped_at_once(tmp_path):
    dial = Dial()
    v = make(tmp_path, dial, FakeTrustAI(context(consent=False, observations="")))
    v.handle_event(*event())
    row = v.calls()[0]
    assert dial.placed == [] and row["status"] == "skipped" and "consent" in row["next_action"] and not row["next_try_at"]


def test_the_wait_is_a_setting(tmp_path):
    clock, dial = Clock(), Dial()
    v = make(tmp_path, dial, FakeTrustAI(fail="HTTP 502"), env={"GATE0_VISIT_DATA_WAIT_HOURS": "1"}, now=clock)
    v.handle_event(*event())
    _at(v, clock, 30)
    _at(v, clock, 60)
    assert v.calls()[0]["outcome"] == ESCALATION


def test_observations_of_another_visit_do_not_count(tmp_path):
    dial = Dial()
    v = make(tmp_path, dial, FakeTrustAI(context(visit_id="V-OLD", observations="From an earlier visit")))
    v.handle_event(*event(visit_id="V-1"))
    assert dial.placed == [] and v.calls()[0]["status"] == "waiting"


def test_the_advisory_call_does_not_need_observations(tmp_path):
    dial = Dial()
    ctx = context(observations="", prescription_id="RX-1", prescription_status="approved", prescription_text="1. Spray")
    v = make(tmp_path, dial, FakeTrustAI(ctx))
    v.handle_event(*event(type="prescription_approved", prescription_id="RX-1", visit_id=""))
    assert len(dial.placed) == 1


def test_observations_are_sent_to_the_agent_only_once_it_declares_them(tmp_path):
    dial = Dial()
    v = make(tmp_path, dial, FakeTrustAI(context(observations="Leaf spots")))
    v.handle_event(*event())
    assert "observations_text" not in dial.placed[0][2]             # Sarvam refuses an undeclared variable
    (tmp_path / "b").mkdir()
    dial2 = Dial()
    v2 = make(tmp_path / "b", dial2, FakeTrustAI(context(observations="Leaf spots")),
              env={"SARVAM_VISIT_OBSERVATIONS": "on"})
    v2.handle_event(*event())
    assert dial2.placed[0][2]["observations_text"] == "Leaf spots"
