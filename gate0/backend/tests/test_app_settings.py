"""The Settings page: what it may change, that a change is used at once, and who is told about an escalation."""
import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, time, timedelta, timezone
from http.server import ThreadingHTTPServer

import pytest

from weathercall.contracts import Language
from weathercall.adapters.mailer import RecordingMailer
from weathercall.contracts import AttemptStatus
from weathercall.server import create_session_token, make_handler
from weathercall.service import DashboardService
from weathercall.visits import VisitCalls

IST = timezone(timedelta(hours=5, minutes=30))
A = {"name": "Asha Rao", "email": "asha@example.com", "gets": "own"}
B = {"name": "Boss", "email": "boss@example.com", "gets": "all"}
C = {"name": "Cover", "email": "cover@example.com", "gets": "backup"}


class Mailer(RecordingMailer):
    live = True


class World:
    def __init__(self, path, env=None):
        self.path, self.now = path, datetime(2026, 12, 14, 12, 0, tzinfo=IST)
        self.open(env)

    def open(self, env=None):
        self.mail = Mailer()
        self.svc = DashboardService(str(self.path / "s.db"), env={"GATE0_WEATHER": "mock", **(env or {})}, now=lambda: self.now, mailer=self.mail)
        self.visits = VisitCalls(self.svc, env={}, background=False)
        self.cfg = self.svc.app_settings
        self.cfg.background = False

    def event(self, eid="EV-1", etype="prescription_approved", agronomist="Asha Rao"):
        at = self.now.isoformat(timespec="seconds")
        self.svc.db.execute("INSERT INTO visit_calls(event_id, received_at, event_type, farmer_id, cycle_id, visit_id, agronomist, status, "
                            "updated_at, farmer_name) VALUES(?,?,?,?,?,?,?,?,?,?)", (eid, at, etype, "TA-9", "C1", "V1", agronomist, "received", at, "Ravi"))
        self.svc.db.commit()
        return eid

    def retry(self, eid):
        r = self.svc.db.execute("SELECT status, due_at, error FROM visit_retries WHERE event_id=?", (eid,)).fetchone()
        return tuple(r) if r else None

    def told(self):
        return sorted(to for to, _, _ in self.mail.sent)


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


# ---- saving -------------------------------------------------------------------------------------------------------------------
def test_nothing_changes_until_somebody_saves(w):
    v = w.cfg.values()
    assert (v["visit_hours"], v["weather_hours"], v["weather_time"]) == (["08:00", "20:00"], ["05:00", "22:00"], "09:00")
    assert v["attempts"] == 3 and v["retry_gaps"] == [30, 60] and v["notify_on"] is False
    assert w.svc.status()["scheduledTime"] == "09:00 AM IST" and w.cfg.history() == []


def test_a_saved_setting_is_used_at_once_and_after_a_restart(w):
    w.cfg.save({"visit_hours": ["09:00", "18:00"], "attempts": 2, "retry_gaps": [15, 45], "weather_time": "10:30"}, by="asha")
    for _ in range(2):
        assert (w.visits.plan_from, w.visits.plan_to) == (time(9), time(18))
        assert w.visits.max_attempts == w.svc.settings.max_attempts == 2
        assert w.visits.retry_gaps == w.svc.retry_gaps == (15, 45)
        assert w.svc.daily_time == time(10, 30) and w.svc.status()["scheduledTime"] == "10:30 AM IST"
        w.open()
    h = {x["what"]: x for x in w.cfg.history()}
    assert h["Visit and advisory call hours"]["new"] == "09:00 to 18:00" and h["Tries per call"]["who"] == "asha"


def test_max_attempts_from_the_environment_is_kept_until_changed(tmp_path, monkeypatch):
    monkeypatch.setenv("GATE0_MAX_ATTEMPTS", "5")
    w = World(tmp_path)
    w.cfg.save({"weather_time": "10:00"})
    assert w.svc.settings.max_attempts == 5


@pytest.mark.parametrize("bad", [
    {"visit_hours": ["00:00", "24:00"]}, {"visit_hours": ["23:30", "00:10"]}, {"visit_hours": ["10:00", "10:30"]}, {"evening_call": "25:00"},
    {"visit_hours": ["09:00", "09:00"]}, {"weather_hours": ["20:00", "06:00"]}, {"visit_hours": ["x", "y"]}, {"visit_hours": 5}, {"visit_hours": None}, {"weather_time": "04:00"},
    {"weather_time": ""}, {"weather_hours": ["10:00", "20:00"]}, {"attempts": 0}, {"attempts": 4}, {"attempts": True}, {"attempts": "2"},
    {"retry_gaps": [5, 60]}, {"retry_gaps": [30]}, {"retry_gaps": [30, 999]}, {"retry_gaps": ["", 60]}, {"visit_calls": "yes"}, {"weather_messages": 1}, {"message_channel": "off"},
    {"message_channel": "pigeon"}, {"message_channel": []}, {"notify_level": ""}, {"notify_on": True}, {"consent": False}, {"contacts": "x"}, {"contacts": [1]},
    {"contacts": [{**A, "email": "nope"}]}, {"contacts": [{**A, "name": " "}]}, {"contacts": [A, A]}, {"contacts": [{**A, "gets": "x"}]},
    {"contacts": [{**A, "email": "a@b.co\nBcc: x@y.co"}]}, {}, None, []])
def test_a_wrong_value_saves_nothing_at_all(w, bad):
    with pytest.raises(ValueError):
        w.cfg.save({"soil_hours": ["09:00", "18:00"], **bad} if bad and w.cfg.pre else bad)
    if bad:
        with pytest.raises(ValueError):
            w.cfg.save({"message_channel": "email", **bad})
    assert w.cfg.history() == [] and w.svc.message_channel == "whatsapp_email"


def test_the_history_never_shows_an_email_address(w):
    w.cfg.save({"contacts": [A, B]})
    assert w.cfg.history()[0]["new"] == "Asha Rao, Boss" and "@" not in json.dumps(w.cfg.history())


# ---- hours ----------------------------------------------------------------------------------------------------------------------
def test_waiting_calls_move_into_the_new_hours(w):
    eid = w.event()
    w.visits._queue(eid, 2, w.now.replace(hour=19), "")
    w.cfg.save({"visit_hours": ["09:00", "18:00"]})
    assert w.retry(eid)[1].startswith("2026-12-15T09:00")


@pytest.mark.parametrize("hours,inside,outside,opens", [
    (["00:00", "23:59"], ["01:00", "12:00", "23:30"], [], None),
    (["01:00", "03:00"], ["01:00", "02:59"], ["00:30", "03:01", "12:00"], "01:00"),
    (["20:00", "02:00"], ["20:00", "23:59", "00:00", "01:00", "02:00"], ["02:01", "12:00", "19:59"], "20:00")])
def test_any_time_can_be_set_also_at_night(w, hours, inside, outside, opens):
    """User, 26 Dec 2026: a time set in Settings rings then, even at 1 in the morning."""
    w.cfg.save({"visit_hours": hours})
    w.visits.call_hours = True                                # GATE0_VISIT_CALL_HOURS=on: what a person set still counts
    at = lambda t: w.now.replace(hour=int(t[:2]), minute=int(t[3:]))          # noqa: E731
    for t in inside:
        assert w.visits._window_fit(at(t)) == at(t) and w.visits._in_hours(at(t)), t
    for t in outside:
        got = w.visits._window_fit(at(t))
        assert got.strftime("%H:%M") == opens and timedelta(0) < got - at(t) < timedelta(days=1), t


def test_night_hours_do_not_turn_the_next_morning_into_midnight(w):
    w.cfg.save({"visit_hours": ["00:00", "23:59"], "spray_delay_min": -1})
    day = w.now.date()
    tomorrow = (w.now + timedelta(days=1)).replace(hour=8, minute=0)
    assert w.visits._check_due(w.now, day, None) == w.visits._when_farmer_said(tomorrow.date().isoformat()) == tomorrow
    w.cfg.save({"visit_hours": ["07:00", "20:00"]})
    assert w.visits._check_due(w.now, day, None) == tomorrow.replace(hour=7)          # a day window: its start, as before


def test_all_the_calls_at_one_time_can_be_at_one_in_the_morning(w):
    w.cfg.save({"evening_call": "01:00"})
    assert w.visits._evening_time(w.now) == (w.now + timedelta(days=1)).replace(hour=1, minute=0)


def test_weather_retries_stay_inside_the_weather_hours(w):
    assert w.svc._plan_retry("F1", w.now.date(), 1, AttemptStatus.NO_ANSWER, {})
    w.cfg.save({"weather_hours": ["06:00", "12:20"]})
    assert not w.svc._plan_retry("F1", w.now.date(), 1, AttemptStatus.NO_ANSWER, {})


def test_moving_the_daily_time_into_the_past_never_rings_everybody_now(w):
    w.svc.set_auto_dispatch(True)
    w.cfg.save({"weather_time": "18:00"})
    fired = []
    w.svc.start_fire = lambda day: fired.append(day)
    w.svc._tick_once()
    w.cfg.save({"weather_time": "07:00"})
    w.svc._tick_once()
    assert fired == []
    w.now += timedelta(days=1)
    w.svc._tick_once()
    assert fired == [w.now.date()]


# ---- pausing --------------------------------------------------------------------------------------------------------------------
def test_a_paused_kind_waits_and_goes_out_when_resumed(w):
    a, v = w.event("EV-A"), w.event("EV-V", "visit_completed")
    for e in (a, v):
        w.visits._queue(e, 2, w.now, "")
    done = []
    w.visits.process = lambda e, n=1: done.append(e) or "completed"
    w.visits._packet, w.visits._why_not = (lambda ev: None), (lambda ev, p: "")
    w.cfg.save({"advisory_calls": False, "advisory_messages": False})
    w.visits.run_due_retries()
    assert done == ["EV-V"] and w.retry(a)[0] == "paused"
    w.now += timedelta(hours=10)                                 # 22:00: no time limit while paused, and not due
    w.visits.run_due_retries()
    assert done == ["EV-V"]
    w.cfg.save({"advisory_calls": True})
    assert w.retry(a)[:2] == ("pending", "2026-12-15T08:00:00+05:30")
    w.now = datetime(2026, 12, 15, 8, 0, 30, tzinfo=IST)
    w.visits.run_due_retries()
    assert done == ["EV-V", "EV-A"]


def test_a_paused_call_can_be_cancelled(w):
    e = w.event()
    w.cfg.save({"advisory_calls": False, "advisory_messages": False})
    w.visits._wait_paused(w.visits._row(e), 1, "")
    w.visits.cancel(e, "asha")
    w.cfg.save({"advisory_messages": True})
    assert w.retry(e)[0] == "cancelled"


# ---- messages ---------------------------------------------------------------------------------------------------------------------
class WhatsApp:
    live = True

    def __init__(self):
        self.sent = []

    def send(self, to, kind, values, language=""):
        self.sent.append(to)
        raise ConnectionError("x")


@pytest.mark.parametrize("channel,whatsapps,emails", [("whatsapp_email", 1, 1), ("whatsapp", 1, 0), ("email", 0, 1)])
def test_the_message_channel(tmp_path, channel, whatsapps, emails):
    w = World(tmp_path, {"GATE0_MAIL_TEST_TO": "test@example.com"})
    w.svc.whatsapp = WhatsApp()
    w.cfg.save({"message_channel": channel})
    w.svc.send_whatsapp_once("F1", "2026-12-14", "advisory:1", "advisory", ["x"], "9000000001", email=("s", "b", ""))
    assert (len(w.svc.whatsapp.sent), len(w.mail.sent)) == (whatsapps, emails)


# ---- escalations --------------------------------------------------------------------------------------------------------------------
def on(w, *contacts, **more):
    w.cfg.save({"contacts": list(contacts), "notify_on": True, **more})


def test_the_right_people_are_told(w):
    on(w, A, B, C)
    w.event()
    w.cfg.escalated("1", "TA-9", "agronomy", "leaf spots", "asha  RAO")
    w.cfg.deliver()
    assert w.told() == ["asha@example.com", "boss@example.com"]
    to, subject, body = w.mail.sent[0]
    assert subject == "Needs your help: Ravi" and "leaf spots" in body and "Agronomist: asha" in body


def test_the_backup_is_told_only_when_nobody_else_is(w):
    on(w, A, C)
    w.cfg.escalated("1", "TA-8", "agronomy", "leaf spots", "Someone Else")
    w.cfg.escalated("2", "TA-8", "agronomy", "leaf spots", "Asha Rao")
    w.cfg.deliver()
    assert w.told() == ["asha@example.com", "cover@example.com"]


def test_a_real_case_handed_to_a_person_sends_one_email(w):
    w.event()
    store = w.svc.state_store
    store.ensure_case("EV-1", source_table="visit_calls", farmer_id="TA-9", call_date="2026-12-14", record_kind="prescription_approved")
    from weathercall.state_machine import CallState as S
    for s in (S.CALLING, S.CONNECTED, S.HUMAN_ESCALATION):
        store.transition("EV-1", s, reason="farmer_issue_reported")
    on(w, A)
    store.route_to_awaiting_human("EV-1", escalation_kind="agronomy", agronomist_hint="Asha Rao", reason="leaf spots")
    w.cfg.deliver(); w.cfg.deliver()
    assert w.told() == ["asha@example.com"]


def test_an_alert_that_needs_a_person_is_sent_once(w):
    w.event()
    on(w, B)
    for _ in range(2):
        w.svc._alert("advisory_not_understood", "TA-9", "The farmer did not understand")
    w.svc._alert("inbound_push_failed", "", "x")
    w.cfg.deliver()
    assert w.told() == ["boss@example.com"]


def test_technical_problems_only_when_asked_for(w):
    on(w, B)
    assert w.cfg.escalated("1", "TA-9", "ops", "Callback failed: provider_error") == 0
    assert w.cfg.escalated("2", "TA-9", "agronomy", "my pump failed") == 1
    assert w.cfg.escalated("3", "TA-9", "ops", "stop_calls_requested") == 1
    w.cfg.save({"notify_level": "all"})
    assert w.cfg.escalated("1", "TA-9", "ops", "Callback failed: provider_error") == 1


def test_off_means_off_and_switching_on_sends_nothing_old(w):
    w.cfg.save({"contacts": [B]})
    w.cfg.escalated("1", "TA-9", "agronomy", "x")
    on(w, B)
    w.cfg.deliver()
    assert w.mail.sent == []


def test_a_failed_email_is_tried_three_times_then_the_team_is_told(w):
    on(w, B)
    w.mail.fail = True
    w.cfg.escalated("1", "TA-9", "agronomy", "x")
    for _ in range(5):
        w.cfg.deliver()
        w.now += timedelta(minutes=6)
    assert w.svc.db.execute("SELECT status, tries, note FROM escalation_notices").fetchone()[:] == ("failed", 3, "ConnectionError")
    assert w.svc.alerts()[0]["kind"] == "message_failed" and "@" not in json.dumps(w.svc.alerts())


def test_in_test_mode_only_the_test_address_gets_mail(tmp_path):
    w = World(tmp_path, {"GATE0_MAIL_TEST_TO": "test@example.com"})
    on(w, B)
    w.cfg.escalated("1", "TA-9", "agronomy", "x")
    w.cfg.deliver()
    assert w.cfg.test_email("boss@example.com") == {"sent": True, "test_mode": True}
    assert w.told() == ["test@example.com"] * 2 and w.mail.sent[0][1].startswith("[Test, for Boss]")


def test_a_test_email_goes_only_to_someone_on_the_list(w):
    on(w, B)
    with pytest.raises(ValueError):
        w.cfg.test_email("stranger@example.com")
    w.cfg.test_email("Boss@example.com")
    assert w.told() == ["boss@example.com"]


# ---- the API -----------------------------------------------------------------------------------------------------------------------
@pytest.fixture
def api(w):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(w.svc, {"*"}, token="key", admin_user="admin", admin_password="pw", require_auth=True, visits=w.visits))
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def call(path, body=None, session="", key=""):
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}{path}", data=None if body is None else json.dumps(body).encode())
        if session:
            req.add_header("Authorization", "Bearer " + session)
        if key:
            req.add_header("X-API-Token", key)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
    yield call
    srv.shutdown()
    srv.server_close()


def test_the_api_key_alone_opens_nothing(w, api):
    on(w, B)
    for body in (None, {"changes": {"attempts": 1}}):
        assert api("/api/settings", body)[0] == 401
        assert api("/api/settings", body, key="key")[0] == 401
    assert api("/api/settings/test-email", {"email": B["email"]}, key="key")[0] == 401
    assert w.svc.settings.max_attempts == 3 and w.mail.sent == []


def test_an_administrator_changes_settings_an_operator_only_looks(w, api):
    admin, operator = create_session_token("admin"), create_session_token("op", role="operator")
    code, page = api("/api/settings", {"changes": {"contacts": [B], "attempts": 2}}, session=admin)
    assert code == 200 and page["values"]["attempts"] == 2 and page["history"][0]["who"] == "admin"
    code, page = api("/api/settings", session=operator)
    assert code == 200 and page["can_edit"] is False and "@" not in json.dumps(page)
    assert api("/api/settings", {"changes": {"attempts": 1}}, session=operator)[0] == 403
    assert api("/api/settings/test-email", {"email": B["email"]}, session=operator)[0] == 403
    code, answer = api("/api/settings", {"changes": {"attempts": 9}}, session=admin)
    assert code == 400 and "1, 2 or 3" in answer["error"]
    assert w.svc.settings.max_attempts == 2


# ---- calls and messages are switched separately (user, 13 Dec 2026) ----------------------------------------------------------
from weathercall.adapters.dialers import MockDialler  # noqa: E402
from weathercall.messages import KIND_WEATHER_ONLY  # noqa: E402

FARMER = "farmer_id,name,phone,language,village,district,consent,active,email\nF1,Ravi,9000000001,hi,Mandya,Mandya,yes,yes,f1@example.com\n"


def weather_world(tmp_path):
    w = World(tmp_path)
    w.svc.dialler = MockDialler()
    w.svc.import_csv(FARMER)
    return w


def sent(w):
    return [(r[0], r[1]) for r in w.svc.db.execute("SELECT kind, status FROM dash_messages ORDER BY at").fetchall()]


def test_weather_calls_off_messages_on_the_message_goes_at_the_call_time(tmp_path):
    w = weather_world(tmp_path)
    w.cfg.save({"weather_calls": False})
    w.svc.fire(w.now.date())
    assert sent(w) == [(KIND_WEATHER_ONLY, "sent")] and w.mail.sent[0][0] == "f1@example.com"
    assert "Thank you for speaking" not in w.mail.sent[0][2]
    r = w.svc.db.execute("SELECT status, note FROM dash_results").fetchone()
    assert r[0] == "skipped" and "weather calls are off" in r[1]
    assert w.svc.db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 0          # nobody was rung
    w.svc.fire(w.now.date())
    assert len(w.mail.sent) == 1                                                         # never twice a day


def test_weather_calls_on_messages_off_only_the_call(tmp_path):
    w = weather_world(tmp_path)
    w.cfg.save({"weather_messages": False})
    w.svc.fire(w.now.date())
    assert w.svc.db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 1 and w.mail.sent == []


def test_weather_both_off_nothing_goes(tmp_path):
    w = weather_world(tmp_path)
    w.cfg.save({"weather_calls": False, "weather_messages": False})
    w.svc.fire(w.now.date())
    assert w.mail.sent == [] and w.svc.db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 0
    assert w.svc.db.execute("SELECT COUNT(*) FROM dash_live").fetchone()[0] == 0


def test_weather_calls_switched_off_drop_planned_retries_and_turn_callbacks_into_messages(tmp_path):
    w = weather_world(tmp_path)
    day = w.now.date().isoformat()
    w.svc.db.execute("INSERT INTO dash_retries VALUES(?,?,?,?,?,?)", ("F1", day, 2, w.now.isoformat(), "pending", ""))
    w.svc.db.commit()
    w.svc._schedule_callback("F1", w.now.date(), "at 12:00", now=w.now - timedelta(hours=1))
    w.cfg.save({"weather_calls": False})
    w.svc.run_due_retries(); w.svc.run_due_callbacks()
    assert w.svc.db.execute("SELECT status, note FROM dash_retries").fetchone()[:] == ("dropped", "weather calls are off in Settings")
    assert w.svc.db.execute("SELECT status FROM dash_callbacks").fetchone()[0] == "cancelled"
    assert w.svc.db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 0 and sent(w) == [(KIND_WEATHER_ONLY, "sent")]


class Packet:
    language, advisory_items, advisory_notes, recommends = Language.EN, (), "", False
    name, crop, agronomist_spoken, visit_date, prescription_text, bill_amount, fulfilment_text = (
        "Ravi", "chilli", "Asha", "2026-12-14", "Spray neem oil 5 ml per litre", "1200", "")
    phone, is_demo, observations, advice_only = "9000000001", False, "", ""


@pytest.mark.parametrize("calls,messages,called,messaged", [(True, True, 1, 1), (True, False, 1, 0), (False, True, 0, 1), (False, False, 0, 0)])
def test_advisory_calls_and_messages_are_independent(w, calls, messages, called, messaged):
    w.svc.mail_test_to = "test@example.com"
    e = w.event()
    w.cfg.save({"advisory_calls": calls, "advisory_messages": messages})
    ev = w.visits._row(e)
    done = []
    if calls:
        done.append("call")
        w.visits._whatsapp_after(ev, Packet(), "prescription")
    elif not w.visits._is_paused(ev):
        w.visits._message_instead(ev, Packet(), "prescription", demo=False)
    else:
        w.visits._wait_paused(ev, 1, "")
    assert (len(done), len(w.mail.sent)) == (called, messaged)
    status = w.svc.db.execute("SELECT status, next_action FROM visit_calls WHERE event_id=?", (e,)).fetchone()
    if not calls and messages:
        assert status[0] == "skipped" and "calls are off in Settings (message sent)" in status[1]
    if not calls and not messages:
        assert status[0] == "waiting" and w.retry(e)[0] == "paused"


def test_a_message_instead_of_the_products_call_does_not_promise_a_call(w):
    w.svc.mail_test_to = "test@example.com"
    e = w.event(etype="bill_ready")
    w.cfg.save({"advisory_calls": False})
    w.visits._message_instead(w.visits._row(e), Packet(), "fpo_ready", demo=False)
    assert "We will call you" not in w.mail.sent[0][2]


# ---- the weather during an advisory call, whatever the weather call setting ---------------------------------------------
class CountingWeather:
    label = "test"

    def __init__(self):
        self.asked = 0

    def get_weather(self, place, lat, lon, day):
        from weathercall.contracts import WeatherReport
        self.asked += 1
        return WeatherReport(place, "clear", 20, 31, 10, "test", 8, 60)


def test_the_advisory_agent_gets_the_weather_even_with_weather_calls_off_and_it_is_fetched_once(tmp_path, monkeypatch):
    w = World(tmp_path)
    src = CountingWeather()
    w.svc._weather, w.visits.tool_token = src, "tok"
    w.visits._packet = lambda ev: type("P", (), {"place": "Mandya", "village": "Mandya", "district": "Mandya"})()
    monkeypatch.setattr(w.svc, "_locate", lambda *a: (12.5, 76.9))
    w.cfg.save({"weather_calls": False, "weather_messages": False})
    e = w.event()
    for _ in range(2):
        code, answer = w.visits.weather_for_call(e, "tok")
        assert code == 200 and answer["available"] and answer["temp_max_c"] == 31
    assert src.asked == 1                                           # the second question reuses today's weather


# ---- call trigger delays (changeable on Settings while testing) ----------------------------------------------------------
def test_call_delays_defaults_validation_persistence_and_reschedule(tmp_path):
    w = World(tmp_path)
    vals = w.cfg.values()
    assert vals["visit_delay_min"] == 240 and vals["advisory_delay_min"] == -1      # -1: the T+1 rule (MoM 13 Dec)

    for bad in ({"visit_delay_min": -1}, {"visit_delay_min": 1441}, {"visit_delay_min": True}, {"advisory_delay_min": "3"}):
        with pytest.raises(ValueError):
            w.cfg.save(bad)

    ev_v = w.event("EV-V1", etype="visit_completed")
    w.visits._queue(ev_v, 1, w.now + timedelta(hours=4), "planned_visit_call")
    ev_a = w.event("EV-A1", etype="prescription_approved")
    w.visits._queue(ev_a, 1, w.now + timedelta(hours=12), "waiting_for_fpo")

    w.cfg.save({"visit_delay_min": 3, "advisory_delay_min": 5}, by="tester")
    assert w.visits.call_delay == timedelta(minutes=3)
    assert w.visits.fpo_delay == timedelta(minutes=5)
    assert w.retry("EV-V1")[1] == (w.now + timedelta(minutes=3)).isoformat(timespec="seconds")
    assert w.retry("EV-A1")[1] == (w.now + timedelta(minutes=5)).isoformat(timespec="seconds")

    # Setting persists across restart and immediate (0 min) updates deadline to now
    w.open()
    assert w.visits.call_delay == timedelta(minutes=3) and w.visits.fpo_delay == timedelta(minutes=5)
    w.cfg.save({"visit_delay_min": 0, "advisory_delay_min": 0}, by="tester")
    assert w.visits.call_delay == timedelta(0) and w.visits.fpo_delay == timedelta(0)
    assert w.retry("EV-V1")[1] == w.now.isoformat(timespec="seconds")
    assert w.retry("EV-A1")[1] == w.now.isoformat(timespec="seconds")
    assert w.cfg.page(True)["limits"]["delay"] == [0, 1440]


def test_test_mode_3min_covers_spray_check_retries_and_fpo_followups(tmp_path):
    from trust_ai_demo.fpo_bills import FpoBillStore
    w = World(tmp_path)
    w.cfg.modes_skip_hours = True                       # the local demo (run_demo.py); never on the live server
    bills = FpoBillStore(w.svc.db, w.svc.lock, lambda: w.now, lambda *_: None, env={})
    w.cfg.bind_bills(bills)

    assert w.cfg.values()["spray_delay_min"] == 360
    assert w.cfg.values()["fpo_followup_min"] == 720 and w.cfg.values()["fpo_retry_min"] == 360
    assert w.cfg.values()["fast_retries_3m"] is False

    for bad in ({"spray_delay_min": -2}, {"spray_delay_min": True}, {"fpo_followup_min": -1}, {"fast_retries_3m": "yes"}):
        with pytest.raises(ValueError):
            w.cfg.save(bad)

    ev_sc = w.event("EV-ADV", etype="prescription_approved")
    due_prod = w.visits._plan_spray_check({"event_id": ev_sc, "farmer_id": "F1", "cycle_id": "C1", "visit_id": "V1"})
    assert due_prod == w.visits._window_fit(w.now + timedelta(hours=6))

    # Enable 3-minute testing mode across all calls
    w.cfg.save({
        "visit_delay_min": 3, "advisory_delay_min": 3, "spray_delay_min": 3,
        "fpo_followup_min": 3, "fpo_retry_min": 3, "fast_retries_3m": True,
    }, by="tester")
    assert w.visits.spray_delay == timedelta(minutes=3)
    assert w.visits.retry_gaps == (3, 3) and w.visits.failure_retry_gaps == (3,)
    assert bills.followup_delay_min == 3 and bills.followup_retry_min == 3
    assert w.retry("SC-" + ev_sc)[1] == (w.now + timedelta(minutes=3)).isoformat(timespec="seconds")
    due_3m = w.visits._plan_spray_check({"event_id": "EV-ADV2", "farmer_id": "F1", "cycle_id": "C1", "visit_id": "V1"})
    assert due_3m == w.now + timedelta(minutes=3)

    # Restore production rules via call_mode="production"
    w.cfg.save({"call_mode": "production"}, by="tester")
    assert w.visits.spray_delay == timedelta(hours=6)
    assert w.visits.retry_gaps == (30, 60)
    assert w.visits.bypass_window is False
    assert bills.followup_delay_min == 720 and bills.followup_retry_min == 360

    # Immediate mode bypasses window and sets 0 min across triggers
    w.cfg.save({"call_mode": "immediate"}, by="tester")
    assert w.cfg.values()["visit_delay_min"] == 0 and w.cfg.values()["fpo_followup_min"] == 0
    assert w.visits.bypass_window is True and w.visits.spray_delay == timedelta(0)

    # Switching back to testing mode applies 3 min flow + 24/7 bypass
    w.cfg.save({"call_mode": "testing"}, by="tester")
    assert w.cfg.values()["visit_delay_min"] == 3 and w.cfg.values()["fast_retries_3m"] is True
    assert w.visits.bypass_window is True and w.visits.retry_gaps == (3, 3)

    with pytest.raises(ValueError):
        w.cfg.save({"call_mode": "invalid"})


def test_the_live_server_has_the_short_modes_but_never_rings_outside_the_hours(tmp_path):
    """Testing, Immediate and the 3-minute retries can be chosen live too, inside the calling hours (user, 18 Dec 2026)."""
    w = World(tmp_path)
    assert w.cfg.page(True)["modes_skip_hours"] is False and w.cfg.values()["call_mode"] == "production"
    for mode, gaps in (("testing", (3, 3)), ("immediate", (30, 60))):
        w.cfg.save({"call_mode": mode})
        assert w.cfg.values()["call_mode"] == mode and w.visits.retry_gaps == gaps
        assert w.visits.bypass_window is False
        night = w.now.replace(hour=23, minute=0)
        assert w.visits._in_plan_window(night) is False
        assert w.visits._window_fit(night) == (night + timedelta(days=1)).replace(hour=8)
    w.cfg.save({"call_mode": "production"})
    w.cfg.save({"visit_hours": ["09:00", "18:00"], "retry_gaps": [20, 40]})      # the hours set in Settings are used
    assert (w.visits.plan_from.hour, w.visits.plan_to.hour, w.visits.retry_gaps) == (9, 18, (20, 40))

