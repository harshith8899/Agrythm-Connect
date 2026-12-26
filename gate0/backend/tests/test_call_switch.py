"""The Real / Simulated switch on the live server (user, 18 Dec 2026)."""
import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from test_dashboard_service import D, ONE, A, Scripted, timed
from test_visit_calls import Clock, Dial, event, make as make_visits
from weathercall.call_switch import CallSwitch
from weathercall.server import create_session_token, make_handler


class LiveDial(Dial):
    live, inbound_ready = True, True

    def recording(self, attempt_id):
        return b"audio"


def made(tmp_path):
    dial = LiveDial()
    v = make_visits(tmp_path, dial, now=Clock())
    return v, dial, CallSwitch(v._service, v)


def test_it_starts_real_and_changes_nothing(tmp_path):
    v, dial, sw = made(tmp_path)
    assert sw.status()["real"] is True and v.dialler.live is True
    v.handle_event(*event())
    assert len(dial.placed) == 1


def test_simulated_rings_nobody_and_the_call_is_still_logged(tmp_path):
    v, dial, sw = made(tmp_path)
    assert sw.set(False, "demo")["parts"]["calls"] == "simulated" and v.dialler.live is False
    v.handle_event(*event())
    assert dial.placed == [] and v.calls()[0]["status"] == "completed" and "simulated" in json.dumps(v.calls()[0]).lower()


def test_a_weather_call_is_simulated_too(tmp_path):
    d = Scripted((A.ANSWERED,))
    s, _ = timed(tmp_path, d)
    s.import_csv(ONE)
    sw = CallSwitch(s, SimpleNamespace(dialler=LiveDial(), test_phone=""))
    sw.set(False)
    s.fire(D)
    assert d.calls == [] and len(s.calls()) == 1


def test_the_choice_survives_a_restart(tmp_path):
    v, dial, sw = made(tmp_path)
    sw.set(False, "demo")
    v.dialler = v._service.dialler = dial                     # what a new start of the server sets up
    again = CallSwitch(v._service, v)
    assert again.status()["real"] is False and v.dialler.live is False
    again.set(True, "demo")
    assert v._service._get_setting("calls_simulated") == "0"


def test_the_incoming_line_and_a_call_already_on_the_phone_are_not_touched(tmp_path):
    v, dial, sw = made(tmp_path)
    sw.set(False)
    assert v.dialler.inbound_ready is True                    # farmers who ring us are still known
    assert v.dialler.recording("REAL-1") == b"audio" and v.dialler.recording("mock-1") is None
    assert v.dialler.outputs("REAL-1") == dial.outputs("REAL-1")


def test_who_switched_is_in_the_settings_history(tmp_path):
    v, _, sw = made(tmp_path)
    sw.set(False, "Harshith")
    sw.set(False, "Harshith")                                 # already so: not written twice
    [h] = v._service.app_settings.history()
    assert (h["who"], h["old"], h["new"]) == ("Harshith", "Real", "Simulated") and "Simulated" in h["what"]


@pytest.fixture
def api(tmp_path):
    v, dial, sw = made(tmp_path)
    mock = SimpleNamespace(demo_mode=sw, token="", pre=None)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(v._service, {"*"}, token="T", require_auth=True, visits=v, mock=mock))
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def post(body, role="ops_manager"):
        head = {"X-API-Token": "T", "Content-Type": "application/json"}
        if role:
            head["Authorization"] = f"Bearer {create_session_token('demo', role=role)}"
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/mock-trust-ai/api/demo-mode",
                                     data=json.dumps(body).encode(), headers=head)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
    yield post, sw
    srv.shutdown()
    srv.server_close()


def test_only_a_signed_in_administrator_can_switch(api):
    post, sw = api
    assert post({"real": False}, role=None)[0] == 401 and post({"real": False}, role="agronomist")[0] == 403
    assert post({})[0] == 400 and sw.status()["real"] is True
    assert post({"real": False})[1]["real"] is False


# ---- simulated and real calls are kept apart (user, 20 Dec 2026) -----------------------------------------------------
ADVICE = "Water less for now.\n\nGive fertilizer through the drip as per the schedule."


def advised(tmp_path, env=None):
    from test_visit_calls import FakeTrustAI, context
    dial = LiveDial()
    ctx = {**context(), "prescription_id": "RX-1", "prescription_status": "approved", "advisory_kind": "custom",
           "prescription_text": "Advice: " + ADVICE}
    clock = Clock()
    v = make_visits(tmp_path, dial, FakeTrustAI(ctx), env=env, now=clock)
    return v, dial, CallSwitch(v._service, v), clock


def rx_event(n):
    return event(event_id=f"EV-{n}", type="prescription_approved", visit_id="", prescription_id="RX-1", prescription_version=2)


def test_an_advisory_simulated_first_still_rings_for_real_and_only_once(tmp_path):
    v, dial, sw, _ = advised(tmp_path)
    sw.set(False)
    assert v.handle_event(*rx_event(1))[0] == 202 and dial.placed == []
    assert v.handle_event(*rx_event(2))[1]["status"] == "duplicate"           # twice while simulated: still one
    sw.set(True)
    assert v.handle_event(*rx_event(3))[0] == 202 and len(dial.placed) == 1   # nobody had told the farmer
    assert v.handle_event(*rx_event(4))[1]["status"] == "duplicate" and len(dial.placed) == 1


def test_a_simulated_custom_advisory_says_the_whole_advice(tmp_path):
    v, _, sw, _ = advised(tmp_path)
    sw.set(False)
    v.handle_event(*rx_event(1))
    said = [t["text"] for t in v.calls()[0]["transcript"]]
    for part in ADVICE.split("\n\n"):
        assert part in said
    assert "visited your" not in " ".join(said) and "preparing your advisory" not in " ".join(said)


def test_a_waiting_simulated_call_never_rings_after_switching_back(tmp_path):
    from datetime import timedelta
    v, dial, sw, clock = advised(tmp_path, env={"GATE0_VISIT_CALL_DELAY_HOURS": "1"})
    sw.set(False)
    v.handle_event(*event())
    assert v.calls()[0]["status"] == "waiting"
    sw.set(True)
    assert v.calls()[0]["status"] == "cancelled"
    clock.at += timedelta(hours=1, minutes=1)
    v.run_due_retries()
    assert dial.placed == []


def test_a_waiting_real_call_is_kept_while_simulated_and_rings_after(tmp_path):
    from datetime import timedelta
    v, dial, sw, clock = advised(tmp_path, env={"GATE0_VISIT_CALL_DELAY_HOURS": "1"})
    v.handle_event(*event())
    sw.set(False)
    clock.at += timedelta(hours=1, minutes=1)
    v.run_due_retries()
    assert dial.placed == [] and v.calls()[0]["status"] == "waiting"
    sw.set(True)
    v.run_due_retries()
    assert len(dial.placed) == 1


def test_simulated_calls_do_not_count_as_the_farmers_first_calls(tmp_path):
    v, dial, sw, _ = advised(tmp_path)
    sw.set(False)
    v.handle_event(*rx_event(1))
    assert v._service.confirmed_calls("TA-F001") == 1
    sw.set(True)
    assert v._service.confirmed_calls("TA-F001") == 0


def test_todays_simulated_weather_is_told_again_for_real(tmp_path):
    d = Scripted((A.ANSWERED,))
    s, _ = timed(tmp_path, d)
    s.import_csv(ONE)
    from test_visit_calls import FakeTrustAI
    from weathercall.visits import VisitCalls
    v = VisitCalls(s, env={}, dialler=LiveDial(), trust_ai=FakeTrustAI(), background=False)
    sw = CallSwitch(s, v)
    sw.set(False)
    s.fire(D)
    assert d.calls == [] and len(s.calls()) == 1
    sw.set(True)
    s.fire(D)
    assert len(d.calls) == 1


def test_a_simulated_call_needs_no_phone_number_but_a_real_one_does(tmp_path):
    v, dial, sw, _ = advised(tmp_path)
    v.trust_ai.ctx["phone"] = ""
    sw.set(False)
    v.handle_event(*rx_event(1))
    assert v.calls()[0]["status"] == "completed" and dial.placed == []
    sw.set(True)
    v.handle_event(*rx_event(2))
    real = next(c for c in v.calls() if c["event_id"] == "EV-2")
    assert real["status"] == "waiting" and "No phone number" in real["next_action"] and dial.placed == []


def test_one_waiting_for_a_number_goes_on_when_it_is_looked_at_again(tmp_path):
    from datetime import timedelta
    v, dial, sw, clock = advised(tmp_path)
    v.trust_ai.ctx["phone"] = ""
    v.handle_event(*rx_event(1))                             # real: waits for the number
    v.db.execute("UPDATE visit_calls SET simulated=1")       # as the four of 20 Dec, made before this was fixed
    v.db.commit()
    sw.set(False)
    clock.at += timedelta(minutes=31)
    v.run_due_retries()
    assert v.calls()[0]["status"] == "completed" and dial.placed == []


def test_without_a_number_it_still_joins_the_calls_at_the_set_time(tmp_path):
    """All the day's calls at 14:00: the ones that waited for a number go with the others (user, 20 Dec 2026)."""
    from datetime import timedelta
    v, dial, sw, clock = advised(tmp_path)
    v.trust_ai.ctx["phone"] = ""
    sw.set(False)
    v.evening_at = (clock.at + timedelta(minutes=33)).time()
    v.db.execute("INSERT INTO visit_retries VALUES('EV-1',1,?,'pending','','waiting_for_data')", ((clock.at + timedelta(minutes=30)).isoformat(),))
    v.db.commit()
    v.handle_event(*rx_event(1))
    assert v.calls()[0]["status"] == "waiting" and "every plot" in v.calls()[0]["next_action"]
    clock.at += timedelta(minutes=34)
    v.run_due_retries()
    assert v.calls()[0]["status"] == "completed"
    assert "\n\n".join(ADVICE.split("\n\n")) in "\n\n".join(t["text"] for t in v.calls()[0]["transcript"])      # the approved words


def test_a_real_advisory_at_night_waits_for_the_morning_and_a_simulated_one_does_not(tmp_path):
    """A farmer was rung at 22:20 (21 Dec 2026)."""
    v, dial, sw, clock = advised(tmp_path)
    clock.at = clock.at.replace(hour=22, minute=20)
    v.handle_event(*rx_event(1))
    row = v.calls()[0]
    assert dial.placed == [] and row["status"] == "waiting" and "Outside calling hours" in row["next_action"]
    clock.at = clock.at.replace(hour=v.plan_from.hour, minute=1) + __import__("datetime").timedelta(days=1)
    v.run_due_retries()
    assert len(dial.placed) == 1 and v.calls()[0]["status"] == "completed"
    clock.at = clock.at.replace(hour=22, minute=20)
    sw.set(False)
    v.handle_event(*rx_event(2))
    assert next(c for c in v.calls() if c["event_id"] == "EV-2")["status"] == "completed" and len(dial.placed) == 1


def test_an_advisory_with_a_blank_never_rings(tmp_path):
    v, dial, _, _ = advised(tmp_path)
    v.trust_ai.ctx["prescription_text"] = "Advice: Silicone wetter: [confirmed amount per barrel]"
    v.handle_event(*rx_event(1))
    row = v.calls()[0]
    assert dial.placed == [] and row["status"] == "skipped" and "[confirmed amount per barrel]" in row["next_action"]


# ---- 'Call all': the advisories approved together (user, 23 Dec 2026) -------------------------------------------------------
STEPS = "1. Demo Root Triplex; 10 ml per litre; 2 litres per 200 litre barrel; Foliar spray."


class Plots:
    """Three plots: two of one farmer (the same phone), one of another."""
    phones = {"TA-F001": "9000000001", "TA-F002": "9000000001", "TA-F003": "9000000003"}
    texts = {}

    def context(self, fid):
        n = fid[-1]
        from test_visit_calls import rx_context
        return {**rx_context(prescription_text=self.texts.get(fid, STEPS), prescription_id=f"RX-{n}"), "farmer_id": fid, "cycle_id": f"C-{n}",
                "phone": self.phones[fid], "plot": f"190/{n}", "observations": "", "advisory_kind": "product"}

    def write_outcome(self, *a, **k):
        return True


def sent_together(tmp_path, clock, seconds=40, **env):
    from datetime import timedelta
    dial = Dial()
    v = make_visits(tmp_path, dial, Plots(), env={"GATE0_ADVISORY_FPO_WAIT": "t+1", **env}, now=clock)
    at = (clock.at + timedelta(seconds=seconds)).isoformat()
    for n in "123":
        code, _ = v.handle_event(*batch_event(n, at))
        assert code == 202
    return v, dial


def batch_event(n, at):
    return event(event_id=f"EV-{n}", type="prescription_approved", farmer_id=f"TA-F00{n}", cycle_id=f"C-{n}", prescription_id=f"RX-{n}",
                 visit_id="", call_at=at)


def test_call_all_rings_each_phone_once_and_does_not_wait_for_the_fpo(tmp_path):
    from datetime import timedelta
    clock = Clock()
    clock.at = clock.at.replace(hour=11)
    v, dial = sent_together(tmp_path, clock)
    assert dial.placed == [] and all(c["status"] == "waiting" and "4 at a time" in c["next_action"] for c in v.calls())
    v.run_due_retries()
    assert dial.placed == []                                    # not before its time
    clock.at += timedelta(seconds=41)
    v.run_due_retries()
    said = {p: x for p, _, x in dial.placed}
    assert len(dial.placed) == 2 and len(said) == 2
    both = next(x["prescription_text"] for p, x in said.items() if p.endswith("0001"))
    assert both.count("Triplex") == 1 and "190/1 and 190/2" in both                    # the same products: said once
    assert next(x["prescription_text"] for p, x in said.items() if p.endswith("0003")) == STEPS     # one plot: the usual product call
    v.run_due_retries()
    assert len(dial.placed) == 2


def test_call_all_at_night_waits_for_the_morning(tmp_path):
    clock = Clock()
    clock.at = clock.at.replace(hour=22, minute=20)
    v, dial = sent_together(tmp_path, clock)
    v.run_due_retries()
    assert dial.placed == [] and all(c["next_try_at"][11:16] == f"{v.plan_from:%H:%M}" for c in v.calls())


def test_a_strange_call_time_is_an_ordinary_advisory(tmp_path):
    v = make_visits(tmp_path, Dial(), Plots())
    assert [v._batch_time(x) for x in ("", None, "soon", "2026-12-02T11:00:00")] == [None] * 4


# ---- 'Trigger': observations go together too (user, 23 Dec 2026) ----------------------------------------------------------
def test_observations_sent_together_ring_at_their_time_and_both_kinds_are_one_call(tmp_path):
    from datetime import timedelta

    class Seen(Plots):
        def context(self, fid):
            c = {**super().context(fid), "observations": f"Whiteflies seen on plot {fid[-1]}", "visit_id": f"V-{fid[-1]}"}
            return c if fid == "TA-F001" else {**c, "prescription_text": "", "prescription_status": ""}
    clock = Clock()
    clock.at = clock.at.replace(hour=11)
    dial = Dial()
    v = make_visits(tmp_path, dial, Seen(), env={"GATE0_VISIT_CALL_DELAY_HOURS": "4", "SARVAM_VISIT_OBSERVATIONS": "on"}, now=clock)
    at = (clock.at + timedelta(seconds=40)).isoformat()

    def visit(n):
        return event(event_id=f"EV-V{n}", type="visit_completed", farmer_id=f"TA-F00{n}", cycle_id=f"C-{n}", visit_id=f"V-{n}", call_at=at)
    for body in (visit(1), batch_event("1", at), visit(3)):
        assert v.handle_event(*body)[0] == 202
    v.run_due_retries()
    assert dial.placed == []
    clock.at += timedelta(seconds=41)
    v.run_due_retries()
    said = {p[-4:]: x for p, _, x in dial.placed}
    assert len(dial.placed) == 2, [(c["event_id"], c["status"], c["next_action"]) for c in v.calls()]
    assert "Triplex" in json.dumps(said["0001"]) and "plot 1" in json.dumps(said["0001"])     # both in one call
    assert "plot 3" in json.dumps(said["0003"]) and "Triplex" not in json.dumps(said["0003"])


# ---- Trigger's question says when the phones really ring (user, 24 Dec 2026) ---------------------------------------------
@pytest.mark.parametrize("now,waits", [("2026-12-24T21:11:00+05:30", "2026-12-25T08:00+05:30"),
                                       ("2026-12-24T20:59:40+05:30", "2026-12-25T08:00+05:30"),     # over before it would ring
                                       ("2026-12-24T06:15:00+05:30", "2026-12-24T08:00+05:30"),
                                       ("2026-12-24T12:00:00+05:30", ""), ("2026-12-24T20:58:00+05:30", "")])
def test_the_switch_says_when_a_call_sent_now_rings(tmp_path, now, waits):
    v = make_visits(tmp_path, LiveDial(), env={"GATE0_CALL_WINDOW": "08:00-21:00"}, now=Clock(datetime.fromisoformat(now)))
    sw = CallSwitch(v._service, v)
    assert sw.status()["waits_until"] == waits
    assert sw.set(False, "demo")["waits_until"] == ""         # a simulated call does not wait for the hours


def test_the_time_that_is_shown_is_the_time_the_call_is_queued_for(tmp_path):
    clock = Clock(datetime.fromisoformat("2026-12-24T21:11:00+05:30"))
    v = make_visits(tmp_path, LiveDial(), env={"GATE0_CALL_WINDOW": "08:00-21:00"}, now=clock)
    at = clock.at + timedelta(seconds=35)
    assert CallSwitch(v._service, v).rings_at(at) == v._batch_time(at.isoformat())


def test_an_advisory_rings_at_one_in_the_morning_when_the_hours_allow_it(tmp_path):
    from test_visit_calls import FakeTrustAI, context
    for hours, rings in ((["08:00", "21:00"], 0), (["00:00", "23:59"], 1), (["20:00", "02:00"], 1)):
        dial, path = LiveDial(), tmp_path / hours[0].replace(":", "")
        path.mkdir()
        trust = FakeTrustAI(context(prescription_status="approved", prescription_id="RX-1", prescription_text="1. Mancozeb; 2.5 g per litre; spray."))
        v = make_visits(path, dial, trust=trust, now=Clock(datetime.fromisoformat("2026-12-26T01:00:00+05:30")))
        v._service.app_settings.save({"visit_hours": hours})
        v.handle_event(*event(type="prescription_approved", prescription_id="RX-1", occurred_at="2026-12-26T01:00:00+05:30"))
        assert len(dial.placed) == rings, (hours, v.calls()[:1])
