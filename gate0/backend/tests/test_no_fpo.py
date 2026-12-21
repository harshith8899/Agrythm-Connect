"""A farmer with no FPO (chosen in the Excel import, or when the advisory is approved) is not kept waiting for an FPO's bill
(user, 19 Dec 2026). The products question stays; only the wait goes."""
from datetime import datetime

from test_fpo_calls import RX, T0, ev, heard, row
from test_visit_calls import IST, Clock, Dial, FakeTrustAI, context, make
from weathercall.adapters.trust_ai_http import to_context

LATE = datetime(2026, 12, 2, 22, 30, tzinfo=IST)


def _approved(tmp_path, **ctx):
    dial = Dial(out=heard(procured="yes", understood="yes"))
    v = make(tmp_path, dial, FakeTrustAI(context(**{**RX, **ctx})), now=Clock(T0), env={"GATE0_ADVISORY_FPO_WAIT": ""})
    v.handle_event(*ev())
    return v, dial


def test_no_fpo_is_called_at_once_and_still_asked_about_the_products(tmp_path):
    v, dial = _approved(tmp_path, fpo_operator="", has_fpo=False)
    assert [p[2]["call_type"] for p in dial.placed] == ["prescription"]       # not custom: the products are asked first
    assert row(v, "EV-RX")["status"] != "waiting"


def test_with_an_fpo_the_wait_stays(tmp_path):
    v, dial = _approved(tmp_path, has_fpo=True)
    r = row(v, "EV-RX")
    assert dial.placed == [] and r["status"] == "waiting" and "FPO's bill" in r["next_action"]


def test_approved_at_night_is_called_the_next_morning_not_at_night(tmp_path):
    clock = Clock(LATE)
    dial = Dial(out=heard(procured="yes", understood="yes"))
    v = make(tmp_path, dial, FakeTrustAI(context(**RX, fpo_operator="", has_fpo=False)), now=clock,
             env={"GATE0_ADVISORY_FPO_WAIT": ""})
    v.handle_event(*ev())
    r = row(v, "EV-RX")
    assert dial.placed == [] and r["next_try_at"] == "2026-12-03T08:00:00+05:30" and "No FPO" in r["next_action"]
    clock.at = datetime(2026, 12, 3, 8, 0, tzinfo=IST)
    v.run_due_retries(clock.at)
    assert len(dial.placed) == 1                                              # once, and no FPO wait starts then
    assert v.run_fpo_reminders(clock.at) == 0


def test_only_an_fpo_sent_as_empty_means_there_is_none():
    raw = lambda team: {"farmer": {"farmer_id": "TA-F001", "team": team}, "team": team}
    assert to_context(raw({"fpo_operator": ""}))["has_fpo"] is False
    assert to_context(raw({"fpo_operator": "Hanumanth"}))["has_fpo"] is True
    assert to_context(raw({}))["has_fpo"] is True
