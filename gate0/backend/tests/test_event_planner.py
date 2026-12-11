"""ACK-80, the event planner for the visit acknowledgement call (user, 7 Dec 2026, after Chetan's and Sai's points):
one button in Trust AI, Visit done; everything else is automatic.
- The acknowledgement call is not placed at once: it waits 4 hours (GATE0_VISIT_CALL_DELAY_HOURS).
- If the advisory is approved by then, the acknowledgement is skipped: the advisory call tells the farmer instead.
- Otherwise it is placed only with observations (ACK-79), inside 09:00 to 18:00 (Sai); later goes to 09:00 next morning.
- The advisory call and the Call button in the Farmer Directory still call at once (the manual "call now")."""
from datetime import datetime, timedelta

from test_visit_calls import IST, T0, Clock, Dial, FakeTrustAI, context, event, make

PLANNED = {"GATE0_VISIT_CALL_DELAY_HOURS": "4"}


def _at(v, clock, when):
    clock.at = when
    return v.run_due_retries()


def test_visit_done_does_not_call_at_once_but_4_hours_later(tmp_path):
    clock, dial = Clock(), Dial()
    v = make(tmp_path, dial, now=clock, env=PLANNED)
    v.handle_event(*event())
    row = v.calls()[0]
    assert dial.placed == [] and row["status"] == "waiting"
    assert row["next_try_at"] == (T0 + timedelta(hours=4)).isoformat(timespec="seconds")      # 15:30
    assert "advisory" in row["next_action"].lower()
    _at(v, clock, T0 + timedelta(hours=2))
    assert dial.placed == []
    _at(v, clock, T0 + timedelta(hours=4))
    assert len(dial.placed) == 1 and v.calls()[0]["status"] == "completed"


def test_the_acknowledgement_is_skipped_when_the_advisory_is_approved_in_the_meantime(tmp_path):
    clock, dial = Clock(), Dial()
    ctx = context(prescription_id="RX-1", prescription_status="approved", prescription_text="1. Spray")
    trust = FakeTrustAI(ctx)
    v = make(tmp_path, dial, trust, now=clock, env=PLANNED)
    v.handle_event(*event())
    clock.at = T0 + timedelta(hours=1)
    v.handle_event(*event(event_id="EV-RX", type="prescription_approved", prescription_id="RX-1", visit_id=""))
    assert len(dial.placed) == 1 and dial.placed[0][2]["call_type"] == "prescription"     # the advisory: at once
    _at(v, clock, T0 + timedelta(hours=4))
    ack = next(c for c in v.calls() if c["event_id"] == "EV-1")
    assert len(dial.placed) == 1 and ack["status"] == "skipped" and "advisory" in ack["next_action"].lower()
    assert v.state_store.get_case("EV-1")["call_state"] == "S14"


def test_an_advisory_of_an_earlier_visit_does_not_skip_the_acknowledgement(tmp_path):
    clock, dial = Clock(), Dial()
    v = make(tmp_path, dial, FakeTrustAI(context(prescription_id="RX-1", prescription_status="approved",
                                                 prescription_text="1. Spray")), now=clock, env=PLANNED)
    clock.at = T0 - timedelta(days=1)
    v.handle_event(*event(event_id="EV-RX0", type="prescription_approved", prescription_id="RX-1", visit_id=""))
    clock.at = T0
    v.handle_event(*event())
    _at(v, clock, T0 + timedelta(hours=4))
    assert [p[2]["call_type"] for p in dial.placed] == ["prescription", "visit_acknowledgement"]


def test_a_planned_time_after_20_00_moves_to_08_00_next_morning(tmp_path):
    late = datetime(2026, 12, 2, 17, 0, tzinfo=IST)                     # 17:00 + 4 h = 21:00
    clock, dial = Clock(late), Dial()
    v = make(tmp_path, dial, now=clock, env=PLANNED)
    v.handle_event(*event(occurred_at=late.isoformat()))
    assert v.calls()[0]["next_try_at"] == "2026-12-03T08:00:00+05:30"
    _at(v, clock, datetime(2026, 12, 2, 21, 0, tzinfo=IST))
    assert dial.placed == []
    _at(v, clock, datetime(2026, 12, 3, 8, 0, tzinfo=IST))
    assert len(dial.placed) == 1


def test_a_visit_marked_done_at_night_is_called_at_08_00(tmp_path):
    night = datetime(2026, 12, 2, 3, 0, tzinfo=IST)                     # 03:00 + 4 h = 07:00
    clock = Clock(night)
    v = make(tmp_path, Dial(), now=clock, env=PLANNED)
    v.handle_event(*event(occurred_at=night.isoformat()))
    assert v.calls()[0]["next_try_at"] == "2026-12-02T08:00:00+05:30"


def test_no_observations_is_still_no_call_at_once(tmp_path):
    dial = Dial()
    v = make(tmp_path, dial, FakeTrustAI(context(observations="")), env=PLANNED)
    v.handle_event(*event())
    assert dial.placed == [] and v.calls()[0]["status"] == "skipped" and not v.calls()[0]["next_try_at"]


def test_the_call_button_still_calls_at_once(tmp_path):
    dial = Dial()
    v = make(tmp_path, dial, env=PLANNED)
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    assert len(dial.placed) == 1


def test_consent_withdrawn_during_the_wait_means_no_call(tmp_path):
    clock, dial, trust = Clock(), Dial(), FakeTrustAI()
    v = make(tmp_path, dial, trust, now=clock, env=PLANNED)
    v.handle_event(*event())
    trust.ctx = context(consent=False)
    _at(v, clock, T0 + timedelta(hours=4))
    assert dial.placed == [] and v.calls()[0]["status"] == "skipped" and "consent" in v.calls()[0]["next_action"]


def test_the_wait_is_a_setting_and_0_calls_at_once(tmp_path):
    dial = Dial()
    v = make(tmp_path, dial, env={"GATE0_VISIT_CALL_DELAY_HOURS": "0"})
    v.handle_event(*event())
    assert len(dial.placed) == 1


def test_the_default_wait_is_4_hours(tmp_path):
    from weathercall.visits import VisitCalls
    from weathercall.service import DashboardService
    from weathercall.adapters.mailer import RecordingMailer
    s = DashboardService(str(tmp_path / "d.db"), env={"GATE0_WEATHER": "mock"}, now=lambda: T0, mailer=RecordingMailer())
    v = VisitCalls(s, env={}, dialler=Dial(), trust_ai=FakeTrustAI(), background=False)
    assert v.call_delay == timedelta(hours=4)


def test_a_waiting_acknowledgement_can_be_cancelled(tmp_path):
    clock, dial = Clock(), Dial()
    v = make(tmp_path, dial, now=clock, env=PLANNED)
    v.handle_event(*event())
    assert v.cancel("EV-1", "demo") == "cancelled"
    _at(v, clock, T0 + timedelta(hours=4))
    assert dial.placed == []


def test_a_call_planned_for_exactly_20_00_is_placed_at_20_00(tmp_path):
    late = datetime(2026, 12, 2, 16, 0, tzinfo=IST)                     # 16:00 + 4 h = 20:00, the window's last minute
    clock, dial = Clock(late), Dial()
    v = make(tmp_path, dial, now=clock, env=PLANNED)                     # user, 9 Dec 2026: dialled at 20:00, may run on
    v.handle_event(*event(occurred_at=late.isoformat()))
    assert v.calls()[0]["next_try_at"] == "2026-12-02T20:00:00+05:30"
    _at(v, clock, datetime(2026, 12, 2, 20, 0, tzinfo=IST))
    assert len(dial.placed) == 1
