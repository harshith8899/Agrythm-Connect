"""The "did you do it?" call on the farmer's own day, for product and custom advisories, and the answers in the agronomist's
Google Sheet (CEO and user, 23 Dec 2026). Made-up farmers and a made-up sheet."""
from datetime import datetime, time, timedelta

import pytest

from test_evening_call import SEVEN, send
from test_evening_call import setup as evening
from test_fpo_calls import FPO, ev, heard, row, setup
from test_visit_calls import IST, T0, Clock, Dial, FakeTrustAI, context, make
from weathercall.follow_sheet import HEADER, TAB
from weathercall.one_way import advice_for_the_voice

NOW = {"GATE0_ADVISORY_FPO_WAIT": "0"}
DAY = lambda d, h=8: datetime(2026, 12, d, h, 0, tzinfo=IST)      # noqa: E731


class Sheet:
    ready = True

    def __init__(self):
        self.rows, self.fail, self.calls = {}, None, 0

    def upsert(self, tab, header, lines):
        self.calls += 1
        assert tab == TAB and header == HEADER and all(len(x) == len(header) for x in lines)
        if self.fail:
            raise self.fail
        self.rows.update({x[0]: dict(zip(header, x)) for x in lines})


def _product(tmp_path, **out):
    v, dial, clock = setup(tmp_path, out=heard(procured="yes", understood="yes", **out), env=NOW)
    v.sheet = Sheet()
    v.handle_event(*ev())
    return v, dial, clock


def _custom(tmp_path, out=None, dial=None, env=None, **ctx):
    clock, dial = Clock(T0), dial or Dial(out=out or heard(understood="yes"))
    text = {"prescription_status": "approved", "prescription_text": "Advice: Harvest the crop.", "advisory_kind": "custom", "follow_up": True, **ctx}
    v = make(tmp_path, dial, FakeTrustAI(context(prescription_id="RX-1", **text)), now=clock, env={**FPO, **(env or {})})
    v.handle_event(*ev())
    return v, dial, clock


AT = lambda d, h, m=0: datetime(2026, 12, d, h, m, tzinfo=IST)      # noqa: E731


@pytest.mark.parametrize("said, due", [
    ("2026-12-05 08:30", AT(5, 14, 30)),                # a day and a time: 6 hours after it
    ("2026-12-05 17:00", AT(6, 8)),                     # 23:00 is outside the calling hours: their next start
    ("2026-12-02 08:00", AT(2, 17, 30)),                # a time already past: from the call (11:30)
    ("2026-12-05", AT(6, 8)), ("2026-12-02", AT(3, 8)), ("2026-12-05 00:00", AT(6, 8)), ("tomorrow", AT(4, 8)),     # only a day
    ("", AT(2, 17, 30)), ("2025-12-05 10:00", AT(2, 17, 30)), ("2027-12-05", AT(2, 17, 30)), ("2026-12-05 31:00", AT(6, 8))])
def test_the_call_goes_six_hours_after_the_time_he_said(tmp_path, said, due):
    v, dial, clock = _product(tmp_path, planned_spray_at=said)
    assert row(v, "SC-EV-RX")["next_try_at"] == due.isoformat()
    clock.at = due - timedelta(minutes=1)
    v.run_due_retries()
    assert len(dial.placed) == 1
    clock.at = due
    v.run_due_retries()
    assert [p[2]["call_type"] for p in dial.placed] == ["prescription", "spray_check"]


def test_the_wait_is_a_setting_and_waiting_calls_follow_it(tmp_path):
    v, _, _ = _product(tmp_path, planned_spray_at="2026-12-05 08:30")
    for wait, due in ((timedelta(hours=2), AT(5, 10, 30)), (None, AT(6, 8)), (timedelta(0), AT(6, 8)), (timedelta(hours=24), AT(6, 8, 30))):
        v.spray_delay = wait                             # None: "the next morning"; 0 (Immediate mode): never straight after the advice
        v.reschedule_delays()
        assert row(v, "SC-EV-RX")["next_try_at"] == due.isoformat()
    v.spray_delay = timedelta(minutes=1)             # also a short wait counts from the time he said
    v.reschedule_delays()
    assert row(v, "SC-EV-RX")["next_try_at"] == AT(5, 8, 31).isoformat()
    v.spray_delay, v.check_from_call = timedelta(minutes=3), True      # Testing mode: his clock time counts there too
    v.reschedule_delays()
    assert row(v, "SC-EV-RX")["next_try_at"] == AT(5, 8, 33).isoformat()


@pytest.mark.parametrize("said, minutes, due", [
    ("2026-12-02 19:30", 2, AT(2, 19, 32)), ("2026-12-02 12:00", 180, AT(2, 15)), ("2026-12-03 10:00", 5, AT(3, 10, 5)),
    ("", 2, AT(2, 11, 32)), ("2026-12-02", 2, AT(2, 11, 32)), ("2026-12-02 09:00", 2, AT(2, 11, 32))])   # no clock time, or past: from the call
def test_his_time_counts_with_every_wait(tmp_path, said, minutes, due):
    v, _, _ = _product(tmp_path, planned_spray_at=said)
    v.spray_delay, v.plan_to = timedelta(minutes=minutes), time(21)
    v.reschedule_delays()
    assert row(v, "SC-EV-RX")["next_try_at"] == due.isoformat()


def test_testing_mode_without_a_clock_time_counts_from_the_call(tmp_path):
    v, _, _ = _product(tmp_path, planned_spray_at="2026-12-05")
    v.spray_delay, v.check_from_call = timedelta(hours=2), True
    v.reschedule_delays()
    assert row(v, "SC-EV-RX")["next_try_at"] == AT(2, 13, 30).isoformat()


def test_a_check_waits_for_a_newer_advisory_call_that_is_not_finished(tmp_path):
    v, dial, clock = _product(tmp_path)
    clock.at = AT(2, 17, 30)                                 # the question is due
    place, seen = dial.place, []

    def ringing(*a, **k):                                    # and the timer ticks while the newer advisory is on the phone
        if not seen:
            seen.append(True)
            v.run_due_retries()
            seen.append(row(v, "SC-EV-RX")["next_try_at"])
        return place(*a, **k)
    dial.place = ringing
    v.handle_event(*ev(event_id="EV-RX2"))
    assert seen == [True, AT(2, 17, 32).isoformat()] and [p[2]["call_type"] for p in dial.placed] == ["prescription"] * 2
    assert row(v, "SC-EV-RX")["status"] == "cancelled" and row(v, "SC-EV-RX2")["status"] == "waiting"


def test_a_long_custom_text_goes_to_the_voice_in_pieces_and_no_word_changes(tmp_path):
    text = " ".join(f"ಇದು ಸಲಹೆಯ {n} ನೇ ವಾಕ್ಯ, ದಯವಿಟ್ಟು ನಿಧಾನವಾಗಿ ಕೇಳಿ ಮತ್ತು ಹೀಗೆ ಮಾಡಿ: Demo Brand: 1.7 ಲೀಟರ್." for n in range(1, 13))
    _, dial, _ = _custom(tmp_path, prescription_text="Advice: " + text)
    said = dial.placed[0][2]["prescription_text"]
    assert said.replace("।", ".") == "Advice: " + text and max(map(len, said.split("।"))) <= 420
    assert advice_for_the_voice("Advice: ಒಂದು.\n\n" + text).replace("।", ".") == "Advice: ಒಂದು.\n\n" + text      # line breaks stay
    (tmp_path / "b").mkdir()
    _, dial, _ = _custom(tmp_path / "b", prescription_text="Advice: ನೀರು ಕಡಿಮೆ ಮಾಡಿ. ನಾಳೆ ನೋಡಿ.")
    assert dial.placed[0][2]["prescription_text"] == "Advice: ನೀರು ಕಡಿಮೆ ಮಾಡಿ. ನಾಳೆ ನೋಡಿ."


def test_his_day_counts_also_when_he_still_has_to_buy(tmp_path):
    v, _, _ = setup(tmp_path, out=heard(procured="no", understood="yes", procure_date="2026-12-04", planned_spray_at="2026-12-07"), env=NOW)
    v.handle_event(*ev())
    assert row(v, "SC-EV-RX")["next_try_at"] == DAY(8).isoformat()


def test_not_yet_is_asked_again_on_his_new_day_three_calls_at_most(tmp_path):
    v, dial, clock = _product(tmp_path, planned_spray_at="2026-12-02")
    for n, (sc, day) in enumerate((("SC-EV-RX", 3), ("SC-EV-RX-2", 5), ("SC-EV-RX-3", 7))):
        assert row(v, sc)["next_try_at"] == DAY(day).isoformat()
        clock.at, dial.out = DAY(day), heard(acknowledged="", sprayed="no", barrier="weather", planned_spray_at=f"2026-12-{day + 1:02d}")
        v.run_due_retries()
        assert ("asking again" in row(v, sc)["next_action"]) is (n < 2)
    clock.at = DAY(20)
    v.run_due_retries()
    assert len(dial.placed) == 4


def test_not_yet_without_a_new_day_does_not_ring_him_every_morning(tmp_path):
    v, dial, clock = _product(tmp_path)
    clock.at, dial.out = DAY(3), heard(acknowledged="", sprayed="no", barrier="labour")
    v.run_due_retries()
    assert row(v, "SC-EV-RX")["outcome"] == "Follow-up Required" and not v._row("SC-EV-RX-2")


def test_a_newer_advisory_replaces_the_waiting_question(tmp_path):
    v, _, _ = _product(tmp_path, planned_spray_at="2026-12-05")
    v.handle_event(*ev(event_id="EV-RX2"))
    assert row(v, "SC-EV-RX")["status"] == "cancelled" and row(v, "SC-EV-RX2")["status"] == "waiting"


# ---- custom advisories -------------------------------------------------------------------------------------------------------
def test_a_ticked_custom_advisory_is_followed_up_and_does_not_speak_of_spraying(tmp_path):
    v, dial, clock = _custom(tmp_path, out=heard(understood="yes", planned_spray_at="2026-12-04"))
    assert row(v, "SC-EV-RX")["next_try_at"] == DAY(5).isoformat()
    clock.at = DAY(5)
    v.run_due_retries()
    sent = dial.placed[-1][2]
    assert sent["call_type"] == "spray_check" and "Harvest" in sent["prescription_text"]
    clock2 = v._opening_kind("spray_check", v._packet(v._row("SC-EV-RX")))
    assert clock2 == "prescription"


def test_without_the_tick_nobody_calls_again(tmp_path):
    v, _, _ = _custom(tmp_path, follow_up=False)
    assert not v._row("SC-EV-RX")


def test_a_one_way_call_is_followed_six_hours_later(tmp_path):
    v, dial, clock = _custom(tmp_path, one_way=True)
    assert dial.placed[0][2]["_one_way"] is True and row(v, "SC-EV-RX")["next_try_at"] == AT(2, 17, 30).isoformat()
    clock.at = AT(2, 17, 30)
    v.run_due_retries()
    assert "_one_way" not in dial.placed[-1][2] and dial.placed[-1][2]["call_type"] == "spray_check"


def test_a_live_agent_that_does_not_know_it_yet_is_not_used_for_it(tmp_path):
    class Live(Dial):
        live = True
    v, dial, _ = _custom(tmp_path, dial=Live(out=heard(understood="yes")))
    assert not v._row("SC-EV-RX") and "ask_when" not in dial.placed[0][2]
    (tmp_path / "b").mkdir()
    v, dial, _ = _custom(tmp_path / "b", dial=Live(out=heard(understood="yes")), env={"SARVAM_VISIT_FOLLOWUP": "on"})
    assert v._row("SC-EV-RX") and dial.placed[0][2]["ask_when"] == "yes"


# ---- several plots in one call -----------------------------------------------------------------------------------------------
def _two_plots(tmp_path):
    v, dial, clock = evening(tmp_path)
    v.sheet = Sheet()
    v.trust_ai.ctx["TA-F011"].update(prescription_status="approved", prescription_id="RX-1", prescription_text="1. Neem oil; 3 ml per litre; spray.")
    send(v, "EV-A10", "prescription_approved", "TA-F010", "C10")
    send(v, "EV-A11", "prescription_approved", "TA-F011", "C11")
    clock.at = SEVEN
    v.run_due_retries(SEVEN)
    return v, dial, clock


def test_two_plots_told_in_one_call_are_asked_about_in_one_call(tmp_path):
    v, dial, clock = _two_plots(tmp_path)
    checks = [r for r in v.calls() if r["event_type"] == "spray_check"]
    assert len(dial.placed) == 1 and len(checks) == 1
    clock.at = datetime.fromisoformat(checks[0]["next_try_at"])
    dial.outputs = lambda _id: heard(acknowledged="", sprayed="yes", spray_time="2026-12-19 18:00")
    v.run_due_retries()
    text = dial.placed[-1][1]["prescription_text"]
    assert len(dial.placed) == 2 and "Mancozeb" in text and "Neem oil" in text and "190/8" in text and "190/7" in text
    v.push_sheet()
    assert {k: (r["Plot"], r["Done?"], r["Done on"]) for k, r in v.sheet.rows.items()} == {
        "EV-A10": ("190/8", "Yes", "2026-12-19 18:00"), "EV-A11": ("190/7", "Yes", "2026-12-19 18:00")}


def test_the_morning_calls_of_many_farmers_run_together(tmp_path):
    v, dial, clock = evening(tmp_path)
    for f, c, e in (("TA-F010", "C10", "EV-1"), ("TA-F020", "C20", "EV-2")):
        v.trust_ai.ctx[f].update(prescription_status="approved", prescription_id="RX-1", prescription_text="1. Neem oil; 3 ml per litre; spray.")
        send(v, e, "prescription_approved", f, c)
    clock.at = SEVEN
    v.run_due_retries(SEVEN)
    dial.most, clock.at = 0, DAY(20)
    assert v.run_due_retries() == 2 and dial.most == 2


# ---- the agronomist's sheet --------------------------------------------------------------------------------------------------
def test_the_sheet_shows_the_plan_and_then_the_answer_in_the_same_line(tmp_path):
    v, dial, clock = _product(tmp_path, planned_spray_at="2026-12-02 17:00")
    assert v.push_sheet() == 1 and v.push_sheet() == 0       # once, until there is news
    r = v.sheet.rows["EV-RX"]
    assert (r["Will do it on"], r["Done?"], r["Next call"], r["Understood"]) == ("2026-12-02 17:00", "", "03 Dec 2026 08:00", "Yes")
    clock.at, dial.out = DAY(3), heard(acknowledged="", sprayed="no", barrier="weather", planned_spray_at="2026-12-04")
    v.run_due_retries(), v.push_sheet()
    r = v.sheet.rows["EV-RX"]
    assert (r["Done?"], r["Problem or reason"], r["Will do it on"], r["Next call"]) == ("Not yet", "weather", "2026-12-04", "05 Dec 2026 08:00")
    clock.at, dial.out = DAY(5), heard(acknowledged="", sprayed="yes", spray_time="2026-12-04 17:30")
    v.run_due_retries(), v.push_sheet()
    r = v.sheet.rows["EV-RX"]
    assert (r["Done?"], r["Done on"], r["Problem or reason"], r["Next call"]) == ("Yes", "2026-12-04 17:30", "", "")
    assert len(v.sheet.rows) == 1 and "9876543210" not in str(v.sheet.rows)


def test_nothing_is_lost_while_the_sheet_is_not_connected_or_fails(tmp_path):
    v, _, clock = _product(tmp_path)
    v.sheet.ready = False
    assert v.push_sheet() == 0 and v.sheet.calls == 0
    v.sheet.ready, v.sheet.fail = True, OSError("x")
    assert v.push_sheet() == 0 and v.push_sheet() == 0 and v.sheet.calls == 1        # not hammered
    assert len([a for a in v._service.alerts() if a["kind"] == "sheet_not_updated"]) == 1
    v.sheet.fail, clock.at = None, clock.at + timedelta(minutes=11)
    assert v.push_sheet() == 1 and "EV-RX" in v.sheet.rows


def test_simulated_calls_never_reach_the_sheet(tmp_path):
    v, _, _ = setup(tmp_path, out=heard(procured="yes", understood="yes"), env=NOW)
    v.sheet, v._sim = Sheet(), lambda: 1
    v.handle_event(*ev())
    assert row(v, "SC-EV-RX") and v.push_sheet() == 0 and not v.sheet.rows
