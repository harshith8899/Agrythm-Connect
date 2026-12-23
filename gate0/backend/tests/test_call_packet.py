"""ACK-79: the call details packet for visit calls, the checks before dialling, and the Gate 0 calling rules
(calling hours and retries) applied to visit and advisory calls."""
import json
from datetime import timedelta

import pytest

from test_visit_calls import A, T0, Clock, Dial, FakeTrustAI, context, event, make
from weathercall.adapters.farm_data_reader import FarmDataReader
from weathercall.call_packet import (OUR_AGRONOMIST, VISIT_MAX_AGE_DAYS, check, from_profile, from_trust_ai,
                                     visit_age_problem, visit_max_age_days)
from weathercall.contracts import (CropCycleRecord, FarmerProfile, Language, VisitRecord)
from weathercall.visits import COMPLETED, ESCALATION, UNRESOLVED

TODAY = T0.date()
HOURS = {"GATE0_VISIT_CALL_HOURS": "on"}         # calling hours on, as in production


def profile(**over):
    base = dict(farmer_id="TA-F001", display_name="Ravi Kumar Patil", language=Language.KN, village="Halbarga",
                district="Bidar", state="Karnataka", consent=True, active=True, is_demo=False, agronomist="Chetan Dabke",
                crop_cycle=CropCycleRecord("TA-C001", "Ginger"),
                last_visit=VisitRecord("V-1", "Chetan Dabke", "2026-12-02T11:00:00+05:30", "Leaf spots on the lower leaves"), phone="9876543210")
    return FarmerProfile(**{**base, **over})


def checked(packet, **over):
    kw = dict(event_farmer_id="TA-F001", event_cycle_id="TA-C001", event_ref="V-1", call_type="visit_acknowledgement",
              today=TODAY, max_age_days=7, test_phone="", clean_phone=lambda p: p if len(p) == 10 else (_ for _ in ()).throw(ValueError()))
    return check(packet, **{**kw, **over})


# ---- the packet ------------------------------------------------------------------------------------------------------
def test_trust_ai_and_the_farmer_tables_give_the_same_packet_shape():
    a = from_trust_ai(context(), "visit_acknowledgement")
    b = from_profile(profile(), "visit_acknowledgement")
    assert a.record().keys() == b.record().keys()
    assert {k: v for k, v in a.record().items() if k != "source"} == {k: v for k, v in b.record().items() if k != "source"}
    assert a.source == "trust_ai" and b.source == "farmer_tables"


def test_a_complete_packet_passes_and_the_call_uses_only_its_values():
    p = from_trust_ai(context(), "visit_acknowledgement")
    assert checked(p) == ""
    assert p.variables("now") == {"farmer_name": "Ravi Kumar Patil", "agronomist_name": "Chetan Dabke", "crop_name": "Ginger",
                                  "village_name": "Halbarga", "call_type": "visit_acknowledgement", "now_text": "now",
                                  "prescription_text": ""}


def test_the_phone_is_never_in_the_record_or_the_repr():
    p = from_trust_ai(context(), "visit_acknowledgement")
    assert "9876543210" not in json.dumps(p.record()) and "9876543210" not in repr(p)
    assert p.record()["phone_on_file"] is True


def test_a_missing_agronomist_is_our_agronomist_never_a_made_up_name():
    p = from_trust_ai(context(agronomist=""), "visit_acknowledgement")
    assert p.variables("now")["agronomist_name"] == OUR_AGRONOMIST and p.record()["agronomist"] == OUR_AGRONOMIST
    assert checked(p) == ""                                   # a missing name does not stop the call


@pytest.mark.parametrize("ctx,reason", [
    (context(consent=False), "No call consent"),
    (context(active=False), "Farmer is inactive"),
    (context(phone=""), "No phone number"),
    (context(cycle_id="TA-C999"), "crop cycle"),
    (context(visit_date=""), "Visit date missing"),
    (context(visit_date="2026-11-20"), "older than 7 days"),
    (context(visit_date="2026-12-05"), "in the future"),
    (context(farmer_id="TA-F002"), "different farmer"),
])
def test_each_missing_or_wrong_value_skips_the_call_with_its_reason(ctx, reason):
    assert reason in checked(from_trust_ai(ctx, "visit_acknowledgement"))


def test_a_farmer_not_found_is_skipped():
    assert checked(None) == "Farmer not found"


def test_the_visit_age_limit_is_seven_days_and_a_setting():
    assert VISIT_MAX_AGE_DAYS == 7 and visit_max_age_days({}) == 7 and visit_max_age_days({"GATE0_VISIT_MAX_AGE_DAYS": "3"}) == 3
    assert visit_max_age_days({"GATE0_VISIT_MAX_AGE_DAYS": "x"}) == 7
    assert visit_age_problem((TODAY - timedelta(days=7)).isoformat(), TODAY, 7) == ""
    assert "older" in visit_age_problem((TODAY - timedelta(days=8)).isoformat(), TODAY, 7)


def test_the_advisory_packet_also_carries_only_an_approved_prescription():
    p = from_trust_ai(context(prescription_id="RX-1", prescription_status="draft", prescription_text="x"), "prescription")
    assert "approved" in checked(p, call_type="prescription", event_ref="RX-1")
    ok = from_trust_ai(context(prescription_id="RX-1", prescription_status="approved", prescription_text="x"), "prescription")
    assert checked(ok, call_type="prescription", event_ref="RX-1") == ""          # no visit-age rule for an advisory


# ---- the visit call uses the packet -----------------------------------------------------------------------------------
def test_the_packet_is_saved_with_the_call_without_the_phone(tmp_path):
    v = make(tmp_path)
    v.handle_event(*event())
    row = v.calls()[0]
    assert row["packet"]["name"] == "Ravi Kumar Patil" and row["packet"]["visit_date"] == "2026-12-02"
    assert row["packet"]["source"] == "trust_ai" and "9876543210" not in json.dumps(v.calls())


def test_a_skipped_call_keeps_the_packet_and_says_why(tmp_path):
    dial = Dial()
    v = make(tmp_path, dial, FakeTrustAI(context(consent=False)))
    v.handle_event(*event())
    row = v.calls()[0]
    assert dial.placed == [] and row["status"] == "skipped" and "consent" in row["next_action"] and row["packet"]["consent"] is False


def test_the_events_own_visit_time_is_the_visit_date(tmp_path):
    dial = Dial()
    v = make(tmp_path, dial, FakeTrustAI(context(visit_date="")))
    v.handle_event(*event(occurred_at="2026-12-01T16:00:00+05:30"))
    assert v.calls()[0]["packet"]["visit_date"] == "2026-12-01"


def test_only_the_visit_agents_declared_variables_are_sent(tmp_path):
    """Sarvam refuses a call that carries a variable the agent does not declare (422): the visit date is checked and
    saved with the call, but never sent to the agent (found 7 Dec 2026: every real visit call failed)."""
    dial = Dial()
    v = make(tmp_path, dial, FakeTrustAI(context()))
    v.handle_event(*event())
    assert set(dial.placed[0][2]) - {"_opening"} == {"farmer_name", "agronomist_name", "crop_name", "village_name", "call_type",
                                      "now_text", "prescription_text"}


def test_an_old_visit_is_not_acknowledged(tmp_path):
    dial = Dial()
    v = make(tmp_path, dial)
    v.handle_event(*event(occurred_at="2026-11-20T10:00:00+05:30"))
    assert dial.placed == [] and "older than 7 days" in v.calls()[0]["next_action"]


def test_the_last_three_calls_go_in_the_packet(tmp_path):
    v = make(tmp_path, trust=FakeTrustAI(context(visit_id="")))
    for n in range(4):                                      # four visits, each on its own day
        v.handle_event(*event(event_id=f"EV-{n}", visit_id=f"V-{n}", occurred_at=f"2026-11-{27 + n}T11:00:00+05:30"))
    rec = next(c for c in v.calls() if c["event_id"] == "EV-3")["packet"]["recent_calls"]
    assert len(rec) == 3 and all(c["kind"] == "visit acknowledgement" and c["outcome"] == COMPLETED for c in rec)


def test_without_trust_ai_the_farmer_tables_are_read(tmp_path):
    from test_visit_calls import SECRET
    from weathercall.adapters.mailer import RecordingMailer
    from weathercall.service import DashboardService
    from weathercall.visits import VisitCalls
    s = DashboardService(str(tmp_path / "v.db"), env={"GATE0_WEATHER": "mock"}, now=lambda: T0, mailer=RecordingMailer())
    reader = FarmDataReader(str(tmp_path / "v.db"))
    reader.prepare()
    dial = Dial()
    v = VisitCalls(s, env={"TRUST_AI_WEBHOOK_SECRET": SECRET}, dialler=dial, trust_ai=None, background=False, farmers=reader)
    v.handle_event(*event(farmer_id="TA-NOBODY"))
    assert dial.placed == [] and v.calls()[0]["next_action"] == "Farmer not found" and v.calls()[0]["status"] == "skipped"


# ---- Gate 0 retries, the same rules as the weather call ---------------------------------------------------------------
def _run(v, clock, *times):
    for t in times:
        clock.at = t
        v.run_due_retries()


def test_unanswered_is_retried_after_30_min_then_1_hour_three_attempts(tmp_path):
    clock, dial = Clock(), Dial(status=A.NO_ANSWER)
    v = make(tmp_path, dial, now=clock)
    v.handle_event(*event())                                      # attempt 1 at 11:30
    row = v.calls()[0]
    assert row["status"] == "retrying" and row["next_try_at"].endswith("12:00:00+05:30") and len(dial.placed) == 1
    _run(v, clock, T0 + timedelta(minutes=30))                    # attempt 2 at 12:00
    assert v.calls()[0]["next_try_at"].endswith("13:00:00+05:30")
    _run(v, clock, T0 + timedelta(minutes=90), T0 + timedelta(hours=4))   # attempt 3 at 13:00, then nothing more
    assert len(dial.placed) == 3 and v.calls()[0]["status"] == "no_answer" and v.calls()[0]["attempts"] == 3


def test_busy_and_heard_but_not_confirmed_are_retried_too(tmp_path):
    v = make(tmp_path, Dial(status=A.BUSY))
    v.handle_event(*event())
    assert v.calls()[0]["status"] == "retrying"
    (tmp_path / "b").mkdir()
    v2 = make(tmp_path / "b", Dial(out={"acknowledged": "", "farmer_issue": "", "callback_time": "", "call_summary": ""}))
    v2.handle_event(*event())
    assert v2.calls()[0]["status"] == "retrying"


def test_no_retry_once_confirmed_or_after_a_farmer_report(tmp_path):
    v = make(tmp_path)
    v.handle_event(*event())
    assert v.calls()[0]["status"] == "completed"
    (tmp_path / "b").mkdir()
    v2 = make(tmp_path / "b", Dial(out={"acknowledged": "", "farmer_issue": "Yellow leaves", "callback_time": ""}))
    v2.handle_event(*event())
    assert v2.calls()[0]["outcome"] == ESCALATION and v2.calls()[0]["status"] == "completed"


def test_a_provider_failure_is_retried_once(tmp_path):
    clock, dial = Clock(), Dial(status=A.FAILED)
    v = make(tmp_path, dial, now=clock)
    v.handle_event(*event())
    _run(v, clock, T0.replace(hour=12), T0.replace(hour=13))
    assert len(dial.placed) == 2 and v.calls()[0]["status"] == "failed"


def test_a_network_drop_is_retried_after_5_minutes_without_counting(tmp_path):
    from weathercall.contracts import ProviderCallResult

    class Drop(Dial):
        def place(self, phone, language_name, variables):
            self.placed.append(phone)
            return ProviderCallResult(A.NO_ANSWER, provider_call_id="X", error="network_drop")
    clock, dial = Clock(), Drop()
    v = make(tmp_path, dial, now=clock)
    v.handle_event(*event())
    assert v.calls()[0]["next_try_at"].endswith("11:35:00+05:30")


def test_a_retry_after_the_call_window_moves_to_the_next_morning(tmp_path):
    v = make(tmp_path, Dial(status=A.NO_ANSWER), now=lambda: T0.replace(hour=19, minute=45), env=HOURS)
    v.handle_event(*event())                                      # user, 9 Dec 2026: retries stay inside 09:00-18:00
    c = v.calls()[0]
    assert c["status"] == "retrying" and c["next_try_at"] == "2026-12-03T08:00:00+05:30"


def test_a_retry_missed_by_more_than_30_minutes_is_dropped(tmp_path):
    clock, dial = Clock(), Dial(status=A.NO_ANSWER)
    v = make(tmp_path, dial, now=clock)
    v.handle_event(*event())
    _run(v, clock, T0.replace(hour=12, minute=45))
    assert len(dial.placed) == 1 and v.calls()[0]["status"] == "no_answer" and "30 min" in v.calls()[0]["next_action"]


def test_the_farmer_is_checked_again_before_a_retry(tmp_path):
    clock, dial, trust = Clock(), Dial(status=A.NO_ANSWER), FakeTrustAI()
    v = make(tmp_path, dial, trust, now=clock)
    v.handle_event(*event())
    trust.ctx = context(consent=False)                           # consent withdrawn in the meantime
    _run(v, clock, T0.replace(hour=12))
    assert len(dial.placed) == 1 and v.calls()[0]["status"] == "skipped" and "consent" in v.calls()[0]["next_action"]


def test_trust_ai_hears_the_result_once_after_the_last_attempt(tmp_path):
    clock, trust = Clock(), FakeTrustAI()
    v = make(tmp_path, Dial(status=A.NO_ANSWER), trust, now=clock)
    v.handle_event(*event())
    assert trust.outcomes == []
    _run(v, clock, T0.replace(hour=12), T0.replace(hour=13))
    assert len(trust.outcomes) == 1 and trust.outcomes[0]["outcome"] == UNRESOLVED


# ---- Gate 0 calling hours ----------------------------------------------------------------------------------------------
def test_an_event_at_night_is_called_in_the_morning(tmp_path):
    clock, dial = Clock(T0.replace(hour=23)), Dial()
    v = make(tmp_path, dial, now=clock, env=HOURS)
    v.handle_event(*event())
    row = v.calls()[0]
    assert dial.placed == [] and row["status"] == "waiting" and row["next_try_at"].startswith("2026-12-03T08:00")
    _run(v, clock, T0.replace(day=3, hour=8, minute=1))
    assert len(dial.placed) == 1 and v.calls()[0]["status"] == "completed"


def test_a_demo_farmer_is_not_held_at_night(tmp_path):
    v = make(tmp_path, Dial(), FakeTrustAI(context(phone="", is_demo=True, call_scenario="completed")),
             now=lambda: T0.replace(hour=23), env=HOURS)
    v.handle_event(*event())
    assert v.calls()[0]["status"] == "completed"                 # simulated: no phone rings


def test_the_call_button_calls_at_any_hour(tmp_path):
    dial = Dial()
    v = make(tmp_path, dial, now=lambda: T0.replace(hour=4), env=HOURS)   # even with calling hours on, as for weather
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1")
    assert len(dial.placed) == 1


def test_at_night_only_the_call_button_rings(tmp_path):
    """Real calls wait for the calling hours (22 Dec 2026; until then they went out at any hour)."""
    dial = Dial()
    v = make(tmp_path, dial, now=lambda: T0.replace(hour=23))
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1")
    assert len(dial.placed) == 1 and v.calls()[0]["status"] == "completed"


def test_visit_retries_run_on_the_dashboard_tick(tmp_path):
    v = make(tmp_path)
    assert v.run_due_retries in v._service.tick_jobs


def test_call_logs_show_retrying_with_the_next_try_and_the_packet(tmp_path):
    from weathercall.server import visit_call_rows
    v = make(tmp_path, Dial(status=A.NO_ANSWER))
    v.handle_event(*event())
    row = visit_call_rows(v.calls(), [])[0]
    assert row["status"] == "Retrying" and row["next_attempt_at"].endswith(", 12:00 PM") and row["attempts_used"] == 1
    assert row["max_attempts"] == 3 and row["call_packet"]["name"] == "Ravi Kumar Patil"
    assert "9876543210" not in json.dumps(row)


def test_a_farmer_trust_ai_does_not_know_is_not_found_not_failed(tmp_path):
    from weathercall.adapters.trust_ai_http import TrustAIError
    dial = Dial()
    v = make(tmp_path, dial, FakeTrustAI(fail="HTTP 404"))
    v.handle_event(*event())
    assert dial.placed == [] and v.calls()[0]["status"] == "skipped" and v.calls()[0]["next_action"] == "Farmer not found"
    (tmp_path / "b").mkdir()
    v2 = make(tmp_path / "b", Dial(), FakeTrustAI(fail="HTTP 503"))      # Trust AI down: not a missing farmer, checked again
    v2.handle_event(*event())
    assert v2.calls()[0]["status"] == "waiting"


def test_the_advisory_and_products_calls_also_carry_the_observations_when_the_agent_declares_them():
    # the agent answers "what is this product for?" from what the agronomist saw (user, 9 Dec 2026)
    from weathercall.call_packet import FPO_READY, PRESCRIPTION, CallPacket
    for ct in (PRESCRIPTION, FPO_READY):
        p = CallPacket(call_type=ct, farmer_id="F-1", name="Ravi", language=Language.EN, consent=True, active=True,
                       observations="Leaf spot on lower leaves")
        assert p.variables("now", with_observations=True)["observations_text"] == "Leaf spot on lower leaves"
        assert "observations_text" not in p.variables("now")            # not declared: never sent (Sarvam refuses it)
    fpo = CallPacket(call_type=FPO_READY, farmer_id="F-1", name="Ravi", language=Language.EN, consent=True, active=True,
                     bill_amount="1800", fulfilment_text="You can collect them at the FPO")
    assert fpo.variables("now")["bill_amount"] == "1800"
