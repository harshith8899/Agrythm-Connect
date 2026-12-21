"""User, 9 Dec 2026:
- A farmer who asks to be called back ("call me after ten minutes") is called again then by Agrythm Connect (calls only,
  no person needed), inside 08:00 to 20:00. Found on a real advisory call that morning: the farmer did not have the
  product yet, asked for a call in 10 minutes, and no call came because a question he asked was saved as a problem.
- Retries after a missed call stay inside 08:00 to 20:00: one that would fall later moves to 08:00 the next day.
- A farmer who asks for a time outside the window is called at the window's next start: only our calls follow it."""
from datetime import datetime, timedelta

from test_fpo_calls import ev, heard, row, setup
from test_visit_calls import IST, T0, A, Clock, Dial, FakeTrustAI, context, event, make
from weathercall.visits import CALLBACK_MAX, FOLLOW_UP


def _visit(tmp_path, out, at=T0, status=A.ANSWERED):
    clock, dial = Clock(at), Dial(status=status, out=out)
    v = make(tmp_path, dial, FakeTrustAI(context()), now=clock)
    v.handle_event(*event())
    return v, dial, clock


def test_call_me_in_ten_minutes_calls_again_in_ten_minutes(tmp_path):
    v, dial, clock = _visit(tmp_path, heard(acknowledged="no", callback_time="in 10 minutes"))
    r = row(v, "EV-1")
    due = T0 + timedelta(minutes=10)
    assert r["status"] == "waiting" and r["outcome"] == FOLLOW_UP and r["next_try_at"] == due.isoformat()
    dial.out = heard()
    clock.at = due
    v.run_due_retries()
    assert len(dial.placed) == 2 and dial.placed[1][2]["call_type"] == dial.placed[0][2]["call_type"]
    assert row(v, "EV-1")["status"] == "completed"


def test_a_clock_time_is_used_as_given(tmp_path):
    v, _, _ = _visit(tmp_path, heard(acknowledged="no", callback_time="2026-12-02 16:30"))
    assert row(v, "EV-1")["next_try_at"] == "2026-12-02T16:30:00+05:30"


def test_a_call_back_after_the_window_goes_next_morning(tmp_path):
    v, _, _ = _visit(tmp_path, heard(acknowledged="no", callback_time="2026-12-02 20:30"))
    assert row(v, "EV-1")["next_try_at"] == "2026-12-03T08:00:00+05:30"


def test_call_backs_stop_after_the_limit(tmp_path):
    v, dial, clock = _visit(tmp_path, heard(acknowledged="no", callback_time="in 10 minutes"))
    for _ in range(CALLBACK_MAX):
        clock.at = clock.at + timedelta(minutes=10)
        v.run_due_retries()
    r = row(v, "EV-1")
    assert len(dial.placed) == CALLBACK_MAX + 1 and r["status"] != "waiting" and r["outcome"] == FOLLOW_UP


def test_no_products_yet_is_called_again_even_if_the_farmer_also_asked_something(tmp_path):
    v, dial, clock = setup(tmp_path, out=heard(procured="no", procure_date="2026-12-02 11:41", callback_time="in 10 minutes",
                                               farmer_issue="asked about the visit observations"),
                           env={"GATE0_ADVISORY_FPO_WAIT": "0"})
    v.handle_event(*ev())
    r = row(v, "EV-RX")
    assert r["status"] == "waiting" and r["next_try_at"] == "2026-12-02T11:41:00+05:30"
    assert "observations" in r["farmer_issue"]


def test_a_retry_that_would_fall_after_20_00_moves_to_08_00_next_day(tmp_path):
    late = datetime(2026, 12, 2, 19, 45, tzinfo=IST)
    v, dial, _ = _visit(tmp_path, None, at=late, status=A.NO_ANSWER)
    r = row(v, "EV-1")
    assert r["status"] == "retrying" and r["next_try_at"] == "2026-12-03T08:00:00+05:30"
    assert "03 Dec 08:00" in r["next_action"]


def test_a_call_back_asked_for_exactly_20_00_is_kept(tmp_path):
    v, _, _ = _visit(tmp_path, heard(acknowledged="no", callback_time="2026-12-02 20:00"))
    assert row(v, "EV-1")["next_try_at"] == "2026-12-02T20:00:00+05:30"      # placed at 20:00, may run past it


def test_a_call_back_asked_for_before_08_00_waits_for_08_00(tmp_path):
    v, _, _ = _visit(tmp_path, heard(acknowledged="no", callback_time="2026-12-03 06:30"))
    assert row(v, "EV-1")["next_try_at"] == "2026-12-03T08:00:00+05:30"


# ---- Darshan's call, 13 Dec 2026: "8:12" at 20:09 was booked for 00:00 ----------------------------------------------------
EVENING = datetime(2026, 12, 13, 20, 9, tzinfo=IST)


def _said(tmp_path, procure_date, window="00:00-23:59"):
    tmp_path.mkdir(parents=True, exist_ok=True)
    v, _, _ = setup(tmp_path, out=heard(procured="no", procure_date=procure_date),
                    env={"GATE0_ADVISORY_FPO_WAIT": "0", "GATE0_CALL_WINDOW": window}, at=EVENING)
    v.handle_event(*ev())
    return row(v, "EV-RX")["next_try_at"]


def test_8_12_said_in_the_evening_is_20_12_today(tmp_path):
    assert _said(tmp_path, "08:12") == "2026-12-13T20:12:00+05:30"
    assert _said(tmp_path / "b", "2026-12-13 08:12") == "2026-12-13T20:12:00+05:30"


def test_a_time_already_past_is_the_next_morning_never_midnight_when_calls_run_all_day(tmp_path):
    assert _said(tmp_path, "20:00") == "2026-12-14T08:00:00+05:30"
    assert _said(tmp_path / "b", "") == "2026-12-14T08:00:00+05:30"


def test_call_me_at_8_27_wins_over_a_date_alone(tmp_path):
    """Ganesh, 13 Dec 2026 at 20:24: "call me at 8:27"; the agent read it back, but procure_date held only the date."""
    v, _, _ = setup(tmp_path, out=heard(procured="no", procure_date="2026-12-13", callback_time="2026-12-13 20:27"),
                    env={"GATE0_ADVISORY_FPO_WAIT": "0", "GATE0_CALL_WINDOW": "00:00-23:59"},
                    at=datetime(2026, 12, 13, 20, 24, tzinfo=IST))
    v.handle_event(*ev())
    assert row(v, "EV-RX")["next_try_at"] == "2026-12-13T20:27:00+05:30"
